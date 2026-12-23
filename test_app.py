import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

import app


class RankedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        app.DB_PATH = Path(self.tmp.name) / "test.sqlite3"
        app.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def bind(self, name, player_id):
        code = app.create_bind_code(name)["code"]
        return app.command_reply(player_id, name, f"/bind {code}")

    def test_bind_match_elo_commands_and_idempotency(self):
        self.assertIn("连接成功", self.bind("Alice", "id-a"))
        self.assertIn("连接成功", self.bind("Bob", "id-b"))
        payload = {
            "match_id": "m1",
            "map": "test-map",
            "duration_sec": 600,
            "players": [
                {"player_id": "id-a", "name": "Alice", "team": 0, "winner": True,
                 "stats": {"unitsKilled": 10}},
                {"player_id": "id-b", "name": "Bob", "team": 1, "winner": False,
                 "stats": {"unitsKilled": 3}},
            ],
        }
        self.assertTrue(app.record_match(payload)["ranked"])
        self.assertTrue(app.record_match(payload)["duplicate"])
        board = app.leaderboard()
        self.assertEqual([p["name"] for p in board], ["Alice", "Bob"])
        self.assertEqual([p["elo"] for p in board], [1016, 984])
        rank_reply = app.command_reply("id-a", "Alice", "/rank")
        self.assertIn("#1", rank_reply)
        self.assertIn("points/分/очков", rank_reply)
        self.assertIn("Alice 1016", app.command_reply("id-b", "Bob", "/top"))
        self.assertEqual(app.find_player("alice")["recent"][0]["stats"]["unitsKilled"], 10)

    def test_unbound_match_is_recorded_but_not_ranked(self):
        result = app.record_match({
            "match_id": "m2",
            "players": [
                {"player_id": "x", "name": "X", "team": 0, "winner": True},
                {"player_id": "y", "name": "Y", "team": 1, "winner": False},
            ],
        })
        self.assertFalse(result["ranked"])
        self.assertEqual(app.leaderboard(), [])

    def test_complete_stats_draw_detail_and_summary(self):
        self.bind("Alice", "id-a")
        self.bind("Bob", "id-b")
        app.record_match({
            "match_id": "win-1", "map": "desert", "duration_sec": 900,
            "players": [
                {"player_id": "id-a", "name": "Alice", "team": 0, "winner": True,
                 "stats": {"unitsKilled": 20, "buildingsKilled": 2, "unitsLost": 5}},
                {"player_id": "id-b", "name": "Bob", "team": 1, "winner": False,
                 "stats": {"unitsKilled": 5, "unitsLost": 20}},
            ],
        })
        app.record_match({
            "match_id": "draw-1", "map": "desert", "duration_sec": 600, "draw": True,
            "players": [
                {"player_id": "id-a", "name": "Alice", "team": 0, "winner": False,
                 "stats": {"unitsKilled": 3, "unitsLost": 3}},
                {"player_id": "id-b", "name": "Bob", "team": 1, "winner": False,
                 "stats": {"unitsKilled": 3, "unitsLost": 3}},
            ],
        })
        alice = app.find_player("Alice")
        self.assertEqual((alice["wins"], alice["losses"], alice["draws"]), (1, 0, 1))
        self.assertEqual(alice["form"], ["D", "W"])
        self.assertEqual(alice["killed_total"], 25)
        self.assertEqual(alice["lost_total"], 8)
        self.assertEqual(alice["maps"][0]["games"], 2)
        self.assertEqual(alice["most_map"]["map"], "desert")
        self.assertEqual(alice["recent5"], ["D", "W"])
        self.assertEqual(alice["total_duration_sec"], 1500)
        self.assertEqual(alice["avg_duration_sec"], 750)
        self.assertGreater(alice["last_match_at"], 0)
        self.assertEqual(alice["opponents"][0]["name"], "Bob")
        self.assertEqual((alice["opponents"][0]["wins"], alice["opponents"][0]["losses"]), (1, 0))
        self.assertIn("毁掉总数", app.INDEX_HTML)
        self.assertIn("毁掉 ${p.killed_total", app.INDEX_HTML)
        self.assertTrue(app.match_detail("draw-1")["draw"])
        self.assertEqual(app.site_summary()["ranked_matches"], 2)
        self.assertIn("最高", app.command_reply("id-a", "Alice", "/stats"))
        self.assertIn("平", app.command_reply("id-a", "Alice", "/history"))

    def test_match_detail_operation_metrics(self):
        self.bind("Alice", "id-a"); self.bind("Bob", "id-b")
        app.record_match({
            "match_id": "rules-1", "map": "crossing", "duration_sec": 1200,
            "replay_name": "r1.replay", "started_at": 1700000000,
            "ended_at": 1700001200, "fog": 2, "income_multiplier": 2.5,
            "nukes_allowed": True, "server_name": "Ranked",
            "game_version": "1.15",
            "players": [
                {"player_id": "id-a", "name": "Alice", "team": 0, "winner": True,
                 "stats": {"unitsKilled": 30, "buildingsKilled": 4,
                           "experimentalsKilled": 1, "unitsLost": 10,
                           "buildingsLost": 2, "credits_end": 4200}},
                {"player_id": "id-b", "name": "Bob", "team": 1, "winner": False,
                 "stats": {"unitsKilled": 8, "unitsLost": 30}},
            ],
        })
        d = app.match_detail("rules-1")
        self.assertEqual(d["ended_at"], 1700001200)
        for hidden in ("started_at", "started_at_estimated", "ended_at_estimated",
                       "server_name", "game_version", "replay_name", "mvp"):
            self.assertNotIn(hidden, d)
        self.assertEqual((d["fog"], d["fog_label"]), (2, "雾：大"))
        self.assertEqual(d["income_multiplier"], 2.5)
        self.assertTrue(d["nukes_allowed"])
        self.assertEqual(d["rules"]["fog_label"], "雾：大")
        self.assertEqual(d["winners"], ["Alice"])
        alice = d["players"][0]
        self.assertNotIn("is_mvp", alice)
        self.assertEqual((alice["killed_total"], alice["lost_total"]), (35, 12))
        self.assertEqual(alice["kd_ratio"], 2.92)
        self.assertEqual((alice["kills_per_min"], alice["losses_per_min"]), (1.75, 0.6))
        self.assertEqual(alice["building_exchange"], 2.0)
        self.assertEqual(alice["experimental_exchange"], 1.0)
        self.assertEqual(alice["credits_end"], 4200)
        self.assertIn("猜", alice["playstyle"])
        recent = app.recent_matches(5)[0]
        self.assertNotIn("mvp", recent)
        self.assertEqual(recent["players"][0]["playstyle"], alice["playstyle"])
        self.assertEqual(recent["fog_label"], "雾：大")
        # Older match without rules: estimated times, rules unknown.
        app.record_match({"match_id": "old-1", "duration_sec": 60, "players": [
            {"player_id": "id-a", "name": "Alice", "team": 0, "winner": True},
            {"player_id": "id-b", "name": "Bob", "team": 1, "winner": False}]})
        old = app.match_detail("old-1")
        self.assertGreater(old["ended_at"], 0)
        self.assertIsNone(old["players"][0]["credits_end"])  # 还没有, not invented
        self.assertIsNone(old["fog"]); self.assertIsNone(old["nukes_allowed"])
        # Migration: pre-existing DB without the new columns.
        legacy = Path(self.tmp.name) / "legacy.sqlite3"
        with sqlite3.connect(legacy) as c:
            c.execute("CREATE TABLE matches (match_id TEXT PRIMARY KEY,"
                      " map_name TEXT NOT NULL DEFAULT '',"
                      " duration_sec INTEGER NOT NULL DEFAULT 0,"
                      " replay_name TEXT NOT NULL DEFAULT '',"
                      " ranked INTEGER NOT NULL DEFAULT 0,"
                      " reason TEXT NOT NULL DEFAULT '',"
                      " created_at INTEGER NOT NULL)")
            c.execute("INSERT INTO matches VALUES ('x','m',10,'',0,'',1700000000)")
        app.DB_PATH = legacy
        app.init_db(); app.init_db()  # idempotent
        with sqlite3.connect(legacy) as c:
            cols = {r[1] for r in c.execute("PRAGMA table_info(matches)")}
        self.assertTrue({"started_at", "ended_at", "fog", "income_multiplier",
                         "nukes_allowed", "server_name", "game_version"} <= cols)
        self.assertEqual(app.match_detail("x")["ended_at"], 1700000000)

    def test_points_tier_report_party_status(self):
        self.bind("Alice", "id-a"); self.bind("Bob", "id-b")
        board = app.leaderboard()
        self.assertEqual(board[0]["points"], 1000)
        self.assertEqual(board[0]["tier"], "黄金")
        self.assertEqual(app.tier_for_elo(1300), "大师")
        self.assertFalse(app.server_status()["available"])
        status = app.record_heartbeat({
            "room_name": "中等地图1v1排位", "map": "crossing", "state": "playing",
            "players": [{"name": "Alice", "team": 0}, {"name": "Bob", "team": 1}]})
        self.assertTrue(status["available"])
        self.assertEqual(status["online_count"], 2)
        report = app.create_report("Alice", "Bob", "挂机", "test")
        self.assertEqual(app.list_reports()[0]["id"], report["id"])
        invite = app.create_party_invite("Alice")
        accepted = app.accept_party_invite(invite["code"], "Bob")
        self.assertEqual((accepted["host"], accepted["guest"]), ("Alice", "Bob"))
        self.assertIn("组队码", app.command_reply("id-a", "Alice", "/party"))
        self.assertIn("举报已收到", app.command_reply("id-a", "Alice", "/report Bob 作弊"))
        for text in ("分数", "房间：", "举报", "力量图"):
            self.assertIn(text, app.INDEX_HTML)
        # 1v1 无组队入口：无组队页面、导航、指令说明；后端 API 保留
        self.assertNotIn("/party", app.PAGES)
        for html in app.PAGES.values():
            self.assertNotIn("组队", html)
            self.assertNotIn('href="/party"', html)
        self.assertNotIn("/party", app.command_reply("id-a", "Alice", "/rankhelp"))
        # 首页排行榜只显示排名、分数、玩家名、胜率，分数在名称前
        self.assertIn("<th>排名</th><th>分数</th><th>玩家</th><th>胜率 %</th></tr>",
                      app.INDEX_HTML)
        for text in ("<th>段位</th>", "<th>胜利</th>", "<th>失败</th>",
                     "<th>总场次</th>", "<th>游戏时长</th>"):
            self.assertNotIn(text, app.INDEX_HTML)
        self.assertIn("[`#${p.rank}`,p.points,p.name,`${p.win_rate}%`].forEach",
                      app.INDEX_HTML)
        self.assertIn("location.href='/players?name='", app.INDEX_HTML)
        self.assertIn("${p.tier}", app.PAGES["/players"])

    def test_disconnect_surrender_penalty_replay_curve(self):
        self.bind("Alice", "id-a"); self.bind("Bob", "id-b")
        app.record_snapshots({"session_id": "s1", "t_sec": 60, "players": [
            {"player_id": "id-a", "name": "Alice", "killed": 5, "lost": 1},
            {"player_id": "id-b", "name": "Bob", "killed": 1, "lost": 5}]})
        app.record_match({
            "match_id": "dc-1", "map": "crossing", "duration_sec": 300,
            "replay_name": "dc.replay", "snapshot_session": "s1",
            "players": [
                {"player_id": "id-a", "name": "Alice", "team": 0, "winner": True,
                 "stats": {"unitsKilled": 10, "unitsLost": 2}},
                {"player_id": "id-b", "name": "Bob", "team": 1, "winner": False,
                 "disconnected": True, "stats": {"unitsKilled": 2, "unitsLost": 10}},
            ]})
        bob = app.find_player("Bob")
        self.assertEqual((bob["disconnects"], bob["penalty_points"]), (1, 10))
        self.assertEqual(bob["elo"], 974)  # 1000 -16 loss -10 disconnect
        detail = app.match_detail("dc-1")
        self.assertTrue(detail["players"][1]["disconnected"])
        self.assertEqual(detail["replay"]["name"], "dc.replay")
        self.assertFalse(detail["replay"]["download_available"])
        self.assertEqual(detail["power_curve_source"], "snapshots")
        self.assertEqual(detail["power_curve"][0]["points"][0]["score"], 4)
        event = app.record_player_event({
            "kind": "surrender", "player_id": "id-b", "name": "Bob",
            "session_id": "s2"})
        self.assertTrue(event["recorded"])
        self.assertEqual(app.find_player("Bob")["surrenders"], 1)
        penalty = app.apply_penalty("Bob", 5, "manual")
        self.assertEqual(penalty["elo"], 969)

    def test_map_pool_has_18_1v1_maps(self):
        pool = app.map_pool()
        self.assertEqual(pool["mode"], "1v1")
        self.assertEqual(pool["count"], 18)
        self.assertEqual(len({m["name"] for m in pool["maps"]}), 18)
        for m in pool["maps"]:
            self.assertTrue(m["file"].endswith(".tmx"))
            self.assertGreater(m["resource_pools"], 0)
            self.assertTrue(m["thumbnail"].startswith("data:image/jpeg;base64,"))
        self.assertIn("1v1 地图（18 张）", app.PAGES["/maps"])
        self.assertNotIn('id="reportForm"', app.INDEX_HTML)
        self.assertNotIn('id="mapPool"', app.INDEX_HTML)
        for path in ["/", "/players", "/matches", "/maps", "/bind", "/report",
                     "/commands", "/login"]:
            self.assertIn("<nav>", app.PAGES[path])
            # 未登录导航不显示最近对局，显示登录
            self.assertNotIn('href="/matches"', app.PAGES[path])
            self.assertIn('href="/login"', app.PAGES[path])
        logged = app.render_page("/", "Alice")
        self.assertIn('href="/matches">最近比赛</a>', logged)
        self.assertIn('id="logoutBtn"', logged)

    def test_account_login_gates_recent_matches_and_bind_code(self):
        result, token = app.register_account("Carol", "secret1")
        self.assertEqual(result["name"], "Carol")
        self.assertEqual(app.account_from_token(token), "Carol")
        with sqlite3.connect(app.DB_PATH) as c:
            stored = c.execute(
                "SELECT password_hash FROM accounts WHERE display_name='Carol'"
            ).fetchone()[0]
        self.assertTrue(stored.startswith("pbkdf2_sha256$"))
        self.assertNotIn("secret1", stored)
        with self.assertRaises(ValueError):
            app.register_account("carol", "secret2")
        with self.assertRaises(app.AuthError):
            app.login_account("Carol", "wrong-password")
        _, token = app.login_account("carol", "secret1")

        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]

        def request(method, path, body=None, cookie=None, accept_language=None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            headers = {"Content-Type": "application/json"}
            if cookie:
                headers["Cookie"] = cookie
            if accept_language:
                headers["Accept-Language"] = accept_language
            conn.request(method, path,
                         json.dumps(body) if body is not None else None,
                         headers)
            resp = conn.getresponse()
            data = resp.read().decode()
            result = (resp.status, resp.getheader("Location"),
                      resp.getheader("Set-Cookie"), data)
            conn.close()
            return result

        try:
            status, location, _, _ = request("GET", "/matches")
            self.assertEqual((status, location), (302, "/login?next=/matches"))
            status, _, _, body = request("GET", "/")
            self.assertEqual(status, 200)
            self.assertNotIn('href="/matches"', body)
            self.assertEqual(request("GET", "/api/matches")[0], 401)
            self.assertEqual(
                request("POST", "/api/bind-code", {"name": "Carol"})[0], 401)
            status, _, set_cookie, _ = request(
                "POST", "/api/login",
                {"name": "Carol", "password": "secret1"})
            self.assertEqual(status, 200)
            self.assertIn("HttpOnly", set_cookie)
            cookie = set_cookie.split(";", 1)[0]
            status, _, _, body = request(
                "GET", "/matches", cookie=cookie,
                accept_language="zh-CN,zh;q=0.9")
            self.assertEqual(status, 200)
            self.assertIn('href="/matches" class=on>最近比赛</a>', body)
            # No manual cookie: device language drives the page.
            _, _, _, body = request(
                "GET", "/", accept_language="ru-RU,ru;q=0.9")
            self.assertIn('<html lang="ru">', body)
            self.assertIn("Главная", body)
            status, _, _, body = request(
                "POST", "/api/bind-code", {"name": "SomeoneElse"},
                cookie=cookie)
            self.assertEqual(status, 200)
            code = json.loads(body)["code"]
            self.assertIn("连接成功",
                          app.command_reply("id-c", "Carol", f"/bind {code}"))
            self.assertEqual(
                request("GET", "/api/matches", cookie=cookie)[0], 200)
            request("POST", "/api/logout", {}, cookie=cookie)
            self.assertEqual(request("GET", "/matches", cookie=cookie)[0], 302)
        finally:
            server.shutdown()
            server.server_close()

    def test_i18n_languages_and_cookie(self):
        codes = [c for c, _ in app.LANG_NAMES]
        for code in ("zh", "en", "ru", "uk", "es", "pt", "tr", "de", "fr",
                     "it", "ja", "nl", "pl", "be", "zh-TW"):
            self.assertIn(code, codes)
            page = app.render_page("/", None, code)
            self.assertIn(f'value="{code}" selected', page)
            self.assertIn("ranked_lang", page)
        en = app.render_page("/", None, "en")
        self.assertIn("<th>Rank</th><th>Points</th><th>Player</th>"
                      "<th>Win %</th>", en)
        self.assertIn("Recent games",
                      app.render_page("/matches", "Alice", "en"))
        self.assertIn('<option value="作弊">Cheating</option>',
                      app.render_page("/report", None, "en"))
        self.assertEqual(app.lang_from_cookie_header("ranked_lang=ru"), "ru")
        self.assertEqual(app.lang_from_cookie_header("ranked_lang=xx"), "en")
        self.assertEqual(app.lang_from_cookie_header("", "uk"), "uk")
        # Device language when no manual choice; manual cookie/query wins.
        self.assertEqual(app.lang_from_cookie_header(
            "", None, "ru-RU,ru;q=0.9,en;q=0.8"), "ru")
        self.assertEqual(app.lang_from_cookie_header(
            "", None, "en-US,en;q=0.9"), "en")
        self.assertEqual(app.lang_from_cookie_header(
            "", None, "zh-Hans-CN,zh;q=0.9"), "zh")
        self.assertEqual(app.lang_from_cookie_header(
            "", None, "zh-TW,zh;q=0.9"), "zh-TW")
        self.assertEqual(app.lang_from_cookie_header(
            "", None, "pt-BR,pt;q=0.9"), "pt")
        self.assertEqual(app.lang_from_cookie_header(
            "", None, "ko-KR,es;q=0.8"), "es")
        self.assertEqual(app.lang_from_cookie_header(
            "ranked_lang=de", None, "ru-RU"), "de")
        self.assertEqual(app.lang_from_cookie_header(
            "ranked_lang=de", "fr", "ru-RU"), "fr")

    def test_in_game_replies_trilingual(self):
        for text in ("", "/rankhelp", "/bind", "/report", "/party",
                     "/top", "/rank", "/unknown"):
            reply = app.command_reply("nobody", "Nobody", text)
            self.assertRegex(reply, r"[A-Za-z]")
            self.assertRegex(reply, r"[\u4e00-\u9fff]")
            self.assertRegex(reply, r"[\u0400-\u04ff]")
        help_reply = app.command_reply("nobody", "Nobody", "/rankhelp")
        self.assertIn("Medium Map 1v1 Ranked", help_reply)
        self.assertIn("中等地图1v1排位", help_reply)
        self.assertIn("Средняя карта 1v1 рейтинг", help_reply)
        self.assertIn("https://rwranked.pythonanywhere.com/", help_reply)
        self.assertLessEqual(len(app.SERVER_NAME_TRI), 64)

    def test_simple_copy_all_languages(self):
        # Same number of strings in every language.
        for vals in app._I18N.values():
            self.assertEqual(len(vals), len(app._I18N_KEYS))
        # Short common words + numbers/symbols, no jargon, on the site.
        zh = app.render_page("/", None, "zh")
        for text in ("雾：大", "钱 x2.5", "核武器：开 ✓", "房间：服务器没消息"):
            self.assertIn(text, zh)
        en = app.render_page("/", None, "en")
        for text in ("Fog: high", "Money x2.5", "Nukes: ON ✓",
                     "Room: no message from server"):
            self.assertIn(text, en)
        jargon = ("心跳", "heartbeat", "绑定账号", "地图池", "指令说明",
                  "玩家查询", "最近对局", "战力曲线", "服务器快照",
                  "补充说明", "请求失败", "加载失败")
        for code, _ in app.LANG_NAMES:
            for path in app.PAGES:
                page = app.render_page(path, "Alice", code)
                for word in jargon:
                    self.assertNotIn(word, page, (code, path, word))
        # Report labels are simple; backend values stay unchanged.
        report_zh = app.render_page("/report", None, "zh")
        self.assertIn('<option value="挂机">离开不玩 (AFK)</option>', report_zh)
        self.assertIn('<option value="刷分">故意输赢</option>', report_zh)
        report_en = app.render_page("/report", None, "en")
        self.assertIn('<option value="挂机">Away / not playing (AFK)</option>',
                      report_en)
        self.assertIn('<option value="刷分">Fake win/loss</option>', report_en)
        # Game replies: EN/ZH/RU, commands exact, no hard words.
        for text in ("/rankhelp", "/bind", "/report", "/top", "/rank"):
            reply = app.command_reply("nobody", "Nobody", text)
            for word in ("绑定", "привяз", "economy", "экономика", "Elo"):
                self.assertNotIn(word, reply)
        self.assertIn("/bind <code/码/код>",
                      app.command_reply("nobody", "Nobody", "/rankhelp"))
        # Plugin + deploy announcements use the same simple tri text.
        root = Path(__file__).parent
        plugin = (root / "plugin" / "RankedPlugin.kt").read_text("utf-8")
        deploy = (root / "deploy" / "configure-rw-hps.py").read_text("utf-8")
        for text in (plugin, deploy):
            for part in ("Fog: high", "雾：大", "Туман: сильный",
                         "Money x2.5", "钱 x2.5", "Деньги x2.5",
                         "Nukes: ON ✓", "核武器：开 ✓",
                         "Ядерное оружие: ВКЛ ✓"):
                self.assertIn(part, text)
            self.assertIn("https://rwranked.pythonanywhere.com/", text)
            for word in ("绑定", "привяз", "economy", "экономика"):
                self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
