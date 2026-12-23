#!/usr/bin/env bash
# Deploy on an Oracle Cloud Ubuntu 24.04 ARM VM.
# Usage:
#   sudo ./deploy/oracle-deploy.sh [domain]
# Example with a free DuckDNS name already pointing at the VM:
#   sudo ./deploy/oracle-deploy.sh myrank.duckdns.org
# Without a domain the stats site is HTTP on the VM public IP.
set -euo pipefail

DOMAIN="${1:-}"
SERVER_NAME="${SERVER_NAME:-Ranked}"
RW_HPS_COMMIT="${RW_HPS_COMMIT:-239a7773a730d72f492b8de1238b43ac1cdc957b}"
BUNDLE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR=/opt/rw-ranked
GAME_DIR=/opt/rw-hps
SRC_DIR=/opt/rw-hps-src
DATA_DIR=/var/lib/rw-ranked
ENV_FILE=/etc/rw-ranked.env

if [[ $EUID -ne 0 ]]; then
  echo "Run with sudo: sudo $0 ${DOMAIN}" >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y \
  ca-certificates caddy curl fontconfig git iptables-persistent \
  openjdk-21-jdk python3 sqlite3 unzip

# Oracle Ubuntu images reject most inbound traffic in iptables, and the OCI
# security list must also allow TCP 80, 443 and 5123 in the web console.
for port in 80 443 5123; do
  if ! iptables -C INPUT -p tcp --dport "$port" -j ACCEPT 2>/dev/null; then
    iptables -I INPUT 1 -p tcp --dport "$port" -j ACCEPT
  fi
done
netfilter-persistent save || true

id rwranked >/dev/null 2>&1 || \
  useradd --system --home-dir "$GAME_DIR" --shell /usr/sbin/nologin rwranked
install -d -o rwranked -g rwranked "$APP_DIR" "$GAME_DIR" "$SRC_DIR" "$DATA_DIR" \
  /var/backups/rw-ranked

if [[ ! -f "$ENV_FILE" ]]; then
  umask 077
  printf 'RANKED_API_TOKEN=%s\nRANKED_API_URL=http://127.0.0.1:8765\n' \
    "$(openssl rand -hex 32)" > "$ENV_FILE"
fi
chmod 600 "$ENV_FILE"

install -o rwranked -g rwranked -m 0644 "$BUNDLE_DIR/app.py" "$APP_DIR/app.py"
python3 -m py_compile "$APP_DIR/app.py"

if [[ "${SKIP_BUILD:-0}" != "1" || ! -f "$GAME_DIR/Server.jar" ]]; then
  if [[ ! -d "$SRC_DIR/.git" ]]; then
    sudo -u rwranked git clone https://github.com/rw-hps/rw-hps.git "$SRC_DIR"
  fi
  sudo -u rwranked git -C "$SRC_DIR" fetch --depth 1 origin "$RW_HPS_COMMIT"
  sudo -u rwranked git -C "$SRC_DIR" checkout --detach "$RW_HPS_COMMIT"
  sudo -u rwranked git -C "$SRC_DIR" reset --hard "$RW_HPS_COMMIT"

  PLUGIN_DIR="$SRC_DIR/Server-Core/src/main/java/net/rwhps/server/plugin/beta/ranked"
  install -d -o rwranked -g rwranked "$PLUGIN_DIR"
  sed 's/^package ranked$/package net.rwhps.server.plugin.beta.ranked/' \
    "$BUNDLE_DIR/plugin/RankedPlugin.kt" > "$PLUGIN_DIR/RankedPlugin.kt"
  chown rwranked:rwranked "$PLUGIN_DIR/RankedPlugin.kt"

  python3 - "$SRC_DIR/Server-Core/src/main/java/net/rwhps/server/custom/LoadCoreCustomPlugin.kt" <<'PY'
import pathlib, sys
path = pathlib.Path(sys.argv[1])
text = path.read_text()
if "RankedPlugin" not in text:
    text = text.replace(
        "import net.rwhps.server.plugin.beta.bind.PlayerBindMain\n",
        "import net.rwhps.server.plugin.beta.bind.PlayerBindMain\n"
        "import net.rwhps.server.plugin.beta.ranked.RankedPlugin\n",
    )
    marker = "        //PluginManage.addPluginClass"
    block = """        PluginManage.addPluginClass(returnTemplate(
                "Ranked", "$coreEx ranked Elo and stats"
        ), RankedPlugin(), mkdir = false, skip = true)

"""
    if marker not in text:
        raise SystemExit("LoadCoreCustomPlugin.kt marker not found")
    text = text.replace(marker, block + marker)
    path.write_text(text)
PY
  chown rwranked:rwranked \
    "$SRC_DIR/Server-Core/src/main/java/net/rwhps/server/custom/LoadCoreCustomPlugin.kt"

  sudo -u rwranked env HOME="$GAME_DIR" GRADLE_OPTS="-Xmx2g" \
    bash -c "cd '$SRC_DIR' && ./gradlew :Server-All:jar --no-daemon"
  JAR="$(find "$SRC_DIR/Server-All/build/libs" -maxdepth 1 -name '*.jar' \
    ! -name '*sources*' ! -name '*javadoc*' | head -n 1)"
  if [[ -z "$JAR" ]]; then
    echo "RW-HPS jar not found after build" >&2
    exit 1
  fi
  install -o rwranked -g rwranked -m 0644 "$JAR" "$GAME_DIR/Server.jar"
fi

cat > /etc/systemd/system/rw-ranked.service <<EOF
[Unit]
Description=Rusted Warfare ranked stats service
After=network.target

[Service]
User=rwranked
Group=rwranked
WorkingDirectory=$APP_DIR
EnvironmentFile=$ENV_FILE
Environment=RANKED_DB=$DATA_DIR/ranked.sqlite3
Environment=RANKED_HOST=127.0.0.1
Environment=RANKED_PORT=8765
ExecStart=/usr/bin/python3 $APP_DIR/app.py
Restart=on-failure
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ReadWritePaths=$DATA_DIR

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/rw-hps.service <<EOF
[Unit]
Description=Rusted Warfare RW-HPS ranked server
After=network.target rw-ranked.service
Wants=rw-ranked.service

[Service]
User=rwranked
Group=rwranked
WorkingDirectory=$GAME_DIR
EnvironmentFile=$ENV_FILE
ExecStart=/bin/bash -c 'tail -f /dev/null | java -Xms512m -Xmx2g -Djava.net.preferIPv4Stack=true -Dfile.encoding=UTF-8 -jar $GAME_DIR/Server.jar'
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ReadWritePaths=$GAME_DIR

[Install]
WantedBy=multi-user.target
EOF

if [[ -n "$DOMAIN" ]]; then
  cat > /etc/caddy/Caddyfile <<EOF
$DOMAIN {
    reverse_proxy 127.0.0.1:8765
}
EOF
else
  cat > /etc/caddy/Caddyfile <<'EOF'
:80 {
    reverse_proxy 127.0.0.1:8765
}
EOF
fi
caddy validate --config /etc/caddy/Caddyfile

install -m 0755 "$BUNDLE_DIR/deploy/backup.sh" /usr/local/bin/rw-ranked-backup
cat > /etc/cron.d/rw-ranked-backup <<'EOF'
17 4 * * * root /usr/local/bin/rw-ranked-backup
EOF

systemctl daemon-reload
systemctl enable --now rw-ranked.service caddy.service
curl -fsS http://127.0.0.1:8765/health >/dev/null
echo "Stats service OK: http://127.0.0.1:8765/health"

if [[ -f "$GAME_DIR/data/Config.json" && -f "$GAME_DIR/data/ConfigServer.json" ]]; then
  SERVER_NAME="$SERVER_NAME" DOMAIN="$DOMAIN" \
    python3 "$BUNDLE_DIR/deploy/configure-rw-hps.py" "$GAME_DIR"
  chown -R rwranked:rwranked "$GAME_DIR/data"
  systemctl enable --now rw-hps.service
  sleep 5
  systemctl --no-pager --full status rw-hps.service || true
  ss -lntp | grep ':5123' || true
  echo "Game address: <VM public IP>:5123"
  if [[ -n "$DOMAIN" ]]; then
    echo "Stats site: https://$DOMAIN"
  else
    echo "Stats site: http://<VM public IP>"
  fi
else
  cat <<EOF

First RW-HPS start still needs your EULA answer.
Run this once, answer Yes to the EULA, No to the web panel,
wait until the server is listening, then press Ctrl+C:

  cd $GAME_DIR
  sudo -u rwranked env HOME=$GAME_DIR bash -c 'set -a; . $ENV_FILE; java -Xms512m -Xmx2g -Djava.net.preferIPv4Stack=true -Dfile.encoding=UTF-8 -jar Server.jar'

Then rerun this deploy script without rebuilding:

  sudo SKIP_BUILD=1 $0 $DOMAIN
EOF
fi
