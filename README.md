# Rusted Warfare Ranked / 铁锈战争排位

Open-source ranked ladder for the strategy game Rusted Warfare: a statistics
website, an RW-HPS server plugin, and 18 original 1v1 maps.
铁锈战争开源排位：战绩网站、RW-HPS 服务器插件、18 张原创 1v1 地图。

Live statistics demo / 在线战绩演示: https://rwranked.pythonanywhere.com/

This is an unofficial community project, not affiliated with the game's
developers. 本项目为非官方社区项目，与游戏开发者无关。

## Parts / 组成部分

- `app.py` — statistics website and Elo service. Python standard library
  only, SQLite storage. Leaderboard (rank, score, name, win rate), player
  profiles, match history (login required), account registration/login,
  bind codes, reporting, 15 languages with automatic device language.
  战绩网站与 Elo 服务，仅 Python 标准库 + SQLite：排行榜（排名、分数、
  名称、胜率）、玩家详情、最近对局（需登录）、账号注册/登录、绑定码、
  举报、15 种语言并随设备系统语言自动切换。
- `wsgi.py` — WSGI entry point for web hosts.
  WSGI 入口，供网站托管使用。
- `plugin/RankedPlugin.kt` — plugin for
  [RW-HPS](https://github.com/rw-hps/rw-hps), the open-source Rusted
  Warfare server (Java 21). Reports match results, heartbeat/online room,
  disconnects and surrender, and adds in-game commands.
  RW-HPS 插件（Java 21）：上报对局结果、心跳/在线房间、掉线与投降，
  并提供游戏内指令。
- `maps/` — 18 different 1v1 maps (`.tmx`) with generation scripts and
  validation reports. Map previews are not included in this repository.
  18 张不同类型的 1v1 地图（`.tmx`）、生成脚本与校验报告；
  地图预览图不在本仓库内。
- `deploy/` — helper scripts: RW-HPS room configuration, a full
  Ubuntu/Oracle-style deployment, and SQLite backup.
  部署辅助脚本：RW-HPS 房间配置、Ubuntu/Oracle 风格完整部署、SQLite 备份。
- `test_app.py` — automated tests. 自动测试。

## Room rules / 房间规则

Server name / 服务器名:
`Medium Map 1v1 Ranked / 中等地图1v1排位 / Средняя карта 1v1 рейтинг`

Fixed rules: heavy fog, 2.5x economy, nukes allowed, maximum 4 players,
no AI. In-game text is English / Chinese / Russian.
固定规则：重雾、2.5 倍经济、不禁核、最多 4 人、无 AI。
游戏内文本为英文 / 中文 / 俄语。

## Commands / 指令

`/rank`, `/stats [name]`, `/history [name]`, `/top`, `/bind <code>`,
`/report`, `/surrender`, `/rules`, `/rankhelp`

Create an account on the website, log in to get a bind code, then enter
`/bind <code>` in game.
先在网站注册并登录拿到绑定码，再在游戏内输入 `/bind <绑定码>`。

## Ranking / 计分

Players start at 1000 Elo; K=32 for the first 30 ranked games, K=16 after.
A match counts only when every human player is bound and there is one
winning team, or a declared draw.
起始 1000 Elo；前 30 场排位 K=32，之后 K=16。
只有所有真人玩家已绑定且只有一个获胜队伍，或明确平局时才计分。

## Run locally / 本地运行

```sh
python3 -m unittest -v
RANKED_API_TOKEN=choose-a-long-random-token python3 app.py
```

Then open `http://127.0.0.1:8765/`. The token is read from the
`RANKED_API_TOKEN` environment variable only — never commit a real token,
database, or `.env` file (see `.gitignore`).
然后打开 `http://127.0.0.1:8765/`。Token 只从环境变量
`RANKED_API_TOKEN` 读取——切勿提交真实 token、数据库或 `.env` 文件
（见 `.gitignore`）。

The game server needs RW-HPS built with `plugin/RankedPlugin.kt` and one
public inbound TCP port (default 5123) so players can connect directly.
`deploy/configure-rw-hps.py` copies the 18 maps into RW-HPS `data/maps/`
and writes the room configuration.
游戏服务器需要把 `plugin/RankedPlugin.kt` 编译进 RW-HPS，并开放一个
公开入站 TCP 端口（默认 5123）供玩家直连。
`deploy/configure-rw-hps.py` 把 18 张地图复制到 RW-HPS `data/maps/`
并写入房间配置。

## Status / 状态

The statistics website is live. The public game room is being hosted on
free-tier infrastructure and may move; in-game behaviour of every map and
command is still being verified with real matches.
战绩网站已上线。公开游戏房间运行在免费托管上，地址可能迁移；
每张地图与指令的游戏内表现仍在用真实对局验证中。

## License / 许可证

AGPL-3.0-or-later — see [LICENSE](LICENSE).

The plugin is compiled into RW-HPS, which is AGPL-3.0, so this project is
published under the same license family: if you run a modified version as
a network service, you must offer its corresponding source to users.
插件编译进 AGPL-3.0 的 RW-HPS，因此本项目以同一许可证发布：
若以网络服务形式运行修改版，必须向用户提供对应源码。

Rusted Warfare and its original game assets belong to their respective
owners; no original game bitmaps or game binaries are included here. The
`.tmx` maps only reference the game's standard tileset paths.
铁锈战争及原版游戏素材归其权利人所有；本仓库不含原版位图或游戏程序，
`.tmx` 地图仅引用游戏标准图块集路径。
