#!/usr/bin/env python3
import json
import os
import shutil
import sys
from pathlib import Path

game_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "/opt/rw-hps")
domain = os.environ.get("DOMAIN", "")
site = f"https://{domain}" if domain else "https://rwranked.pythonanywhere.com/"
SERVER_NAME_TRI = ("Medium Map 1v1 Ranked / 中等地图1v1排位 / "
                   "Средняя карта 1v1 рейтинг")  # 61 chars

core_path = game_dir / "data" / "Config.json"
server_path = game_dir / "data" / "ConfigServer.json"
core = json.loads(core_path.read_text(encoding="utf-8"))
server = json.loads(server_path.read_text(encoding="utf-8"))

core.update(
    {
        "defStartCommand": "start",
        "port": 5123,
        "serverName": os.environ.get("SERVER_NAME", SERVER_NAME_TRI),
        "subtitle": "Points / 分数 / Очки",
        "autoUpList": False,
        "webPort": 0,
    }
)
server.update(
    {
        # In-game announcements are always English / Chinese / Russian.
        "enterAd": (
            f"{SERVER_NAME_TRI} | Site / 网站 / Сайт: {site} | "
            "18 maps · Fog: high · Money x2.5 · Nukes: ON ✓ / "
            "18张地图 · 雾：大 · 钱 x2.5 · 核武器：开 ✓ / "
            "18 карт · Туман: сильный · Деньги x2.5 · Ядерное оружие: ВКЛ ✓ | "
            ".maps, .map <id>, /rules, /rankhelp | "
            f"1. Register: {site} 2. /bind <code> / "
            f"1. 注册：{site} 2. /bind <码> / "
            f"1. Регистрация: {site} 2. /bind <код>"),
        "startAd": (
            "Points count only if both players are connected / "
            "两个玩家都连接账号，才算分数 / "
            "Очки считаются, только если оба игрока подключены | "
            f"Site / 网站 / Сайт: {site}"),
        "maxPlayer": 4,
        "startMinPlayerSize": 2,
        "autoStartMinPlayerSize": -1,
        "maxGameIngTime": 7200,
        "enableAI": False,
        "maxMessageLen": 500,  # room for EN/ZH/RU replies
        "saveRePlayFile": False,
        # RW-HPS real key (BeanServerConfig.defIncome): default income multiplier.
        "defIncome": 2.5,
    }
)
core_path.write_text(json.dumps(core, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
server_path.write_text(
    json.dumps(server, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
print(f"Configured {core_path} and {server_path}")


# --- 1v1 map pool: RW-HPS loads custom maps from data/maps (.tmx/.zip),
# listed in game with .maps and switched with .map <id> (no auto-rotation
# config exists in RW-HPS; ranked_map_pool.json is the rotation order).
maps_src = Path(os.environ.get(
    "MAPS_DIR", Path(__file__).resolve().parent.parent / "maps"))
pool = json.loads((maps_src / "map_pool.json").read_text(encoding="utf-8"))
assert pool["count"] == 18 and len(pool["maps"]) == 18
maps_dst = game_dir / "data" / "maps"
maps_dst.mkdir(parents=True, exist_ok=True)
for entry in pool["maps"]:
    shutil.copy2(maps_src / entry["file"], maps_dst / entry["file"])
rotation = {"mode": "1v1", "count": 18,
            "switch": ".maps, .map <id>",
            "rotation_order": [m["file"] for m in pool["maps"]],
            "maps": pool["maps"]}
(game_dir / "data" / "ranked_map_pool.json").write_text(
    json.dumps(rotation, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"Installed 18 ranked 1v1 maps into {maps_dst}")

# Default room rules: RW-HPS has NO config keys for fog/nukes defaults
# (only defIncome above). Fog/nukes are room fields
# gameLinkServerData.fog (0=off,1=basic,2=heavy) and .nukes
# (true = NoNukes/banned, false = allowed), set at server start by
# RankedPlugin (ServerHessStartPort). This file records the defaults.
rules = {"fog": "heavy", "fog_value": 2, "income": 2.5,
         "nukes_allowed": True, "no_nukes_field": False,
         "server_name": SERVER_NAME_TRI,
         "website": site,
         "languages": ["en", "zh", "ru"],
         "commands": ["/rank", "/stats", "/history", "/top", "/bind <code>",
                      "/report", "/surrender", "/rules", "/rankhelp"]}
(game_dir / "data" / "ranked_rules.json").write_text(
    json.dumps(rules, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("Rules: fog high, money x2.5, nukes ON")
