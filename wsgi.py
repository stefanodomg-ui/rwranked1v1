"""WSGI entry for PythonAnywhere / generic WSGI hosts.

Set RANKED_API_TOKEN and RANKED_DB in the host environment or WSGI file.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import parse_qs, unquote

_BASE = Path(__file__).resolve().parent
os.environ.setdefault("RANKED_DB", str(_BASE / "ranked.sqlite3"))
if not os.environ.get("RANKED_API_TOKEN"):
    _token_file = _BASE / ".ranked_token"
    if _token_file.exists():
        os.environ["RANKED_API_TOKEN"] = _token_file.read_text().strip()

import app

app.init_db()


def _json(start_response, status, payload, headers=None):
    body = json.dumps(payload, ensure_ascii=False).encode()
    start_response(
        status,
        [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
        ] + list(headers or []),
    )
    return [body]


def _redirect(start_response, location):
    start_response("302 Found", [("Location", location),
                                 ("Content-Length", "0")])
    return [b""]


def application(environ, start_response):
    method = environ.get("REQUEST_METHOD", "GET")
    path = (environ.get("PATH_INFO") or "/").rstrip("/") or "/"
    query = parse_qs(environ.get("QUERY_STRING", ""))
    account = app.account_from_cookie_header(environ.get("HTTP_COOKIE", ""))
    secure = (environ.get("HTTP_X_FORWARDED_PROTO", "").lower() == "https"
              or environ.get("wsgi.url_scheme") == "https")
    try:
        if method == "GET" and path in app.PAGES:
            if path in {"/matches", "/bind"} and not account:
                return _redirect(start_response, f"/login?next={path}")
            if path == "/login" and account:
                return _redirect(start_response, "/matches")
            lang = app.lang_from_cookie_header(
                environ.get("HTTP_COOKIE", ""), query.get("lang", [None])[0],
                environ.get("HTTP_ACCEPT_LANGUAGE", ""))
            body = app.render_page(path, account, lang).encode()
            headers = [("Content-Type", "text/html; charset=utf-8"),
                       ("Content-Length", str(len(body)))]
            if query.get("lang", [None])[0] in {c for c, _ in app.LANG_NAMES}:
                headers.append(("Set-Cookie",
                                app.lang_cookie_header(lang, secure)))
            start_response("200 OK", headers)
            return [body]
        if method == "GET" and path == "/health":
            return _json(start_response, "200 OK", {"ok": True})
        if method == "GET" and path == "/api/me":
            if not account:
                return _json(start_response, "401 Unauthorized",
                             {"error": "login required"})
            return _json(start_response, "200 OK", {"name": account})
        if method == "GET" and path == "/api/maps":
            return _json(start_response, "200 OK", app.map_pool())
        if method == "GET" and path == "/api/summary":
            return _json(start_response, "200 OK", app.site_summary())
        if method == "GET" and path == "/api/status":
            return _json(start_response, "200 OK", app.server_status())
        if method == "GET" and path == "/api/reports":
            supplied = environ.get("HTTP_X_RANKED_TOKEN", "")
            if not app.API_TOKEN or supplied != app.API_TOKEN:
                return _json(start_response, "401 Unauthorized", {"error": "invalid token"})
            return _json(start_response, "200 OK", {"reports": app.list_reports()})
        if method == "GET" and path == "/api/leaderboard":
            limit = int(query.get("limit", ["100"])[0])
            return _json(start_response, "200 OK", {"players": app.leaderboard(limit)})
        if method == "GET" and path == "/api/matches":
            if not account:
                return _json(start_response, "401 Unauthorized",
                             {"error": "login required"})
            limit = int(query.get("limit", ["20"])[0])
            return _json(start_response, "200 OK", {"matches": app.recent_matches(limit)})
        if method == "GET" and path.startswith("/api/match/"):
            if not account:
                return _json(start_response, "401 Unauthorized",
                             {"error": "login required"})
            detail = app.match_detail(unquote(path.removeprefix("/api/match/")))
            if detail is None:
                return _json(start_response, "404 Not Found", {"error": "match not found"})
            return _json(start_response, "200 OK", detail)
        if method == "GET" and path.startswith("/api/players/"):
            player = app.find_player(unquote(path.removeprefix("/api/players/")))
            if player is None:
                return _json(start_response, "404 Not Found", {"error": "player not found"})
            if not account:
                player = {**player, "recent": [], "recent5": [], "form": []}
            return _json(start_response, "200 OK", player)
        if method == "POST" and path == "/api/logout":
            app.delete_session(app.session_token_from_cookie_header(
                environ.get("HTTP_COOKIE", "")))
            return _json(start_response, "200 OK", {"ok": True}, [(
                "Set-Cookie", app.session_cookie_header("", secure, clear=True))])
        if method == "POST":
            length = int(environ.get("CONTENT_LENGTH") or 0)
            if length <= 0 or length > app.MAX_BODY:
                raise ValueError("invalid request body size")
            payload = json.loads(environ["wsgi.input"].read(length).decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("JSON object required")
            if path in {"/api/register", "/api/login"}:
                fn = app.register_account if path == "/api/register" else app.login_account
                result, token = fn(payload.get("name", ""),
                                   payload.get("password", ""))
                return _json(start_response, "200 OK", result, [(
                    "Set-Cookie", app.session_cookie_header(token, secure))])
            if path == "/api/bind-code":
                if not account:
                    return _json(start_response, "401 Unauthorized",
                                 {"error": "login required"})
                return _json(
                    start_response, "200 OK", app.create_bind_code(account)
                )
            if path == "/api/report":
                return _json(start_response, "200 OK", app.create_report(
                    payload.get("reporter", ""), payload.get("target", ""),
                    payload.get("reason", ""), payload.get("detail", ""),
                    payload.get("match_id", "")))
            if path == "/api/party/create":
                return _json(start_response, "200 OK",
                             app.create_party_invite(payload.get("name", "")))
            if path == "/api/party/accept":
                return _json(start_response, "200 OK", app.accept_party_invite(
                    payload.get("code", ""), payload.get("name", "")))
            if path in {"/api/matches", "/api/command", "/api/heartbeat",
                        "/api/player-event", "/api/snapshots", "/api/penalty"}:
                supplied = environ.get("HTTP_X_RANKED_TOKEN", "")
                if not app.API_TOKEN or supplied != app.API_TOKEN:
                    return _json(start_response, "401 Unauthorized", {"error": "invalid token"})
                if path == "/api/matches":
                    return _json(start_response, "200 OK", app.record_match(payload))
                if path == "/api/heartbeat":
                    return _json(start_response, "200 OK", app.record_heartbeat(payload))
                if path == "/api/player-event":
                    return _json(start_response, "200 OK", app.record_player_event(payload))
                if path == "/api/snapshots":
                    return _json(start_response, "200 OK", app.record_snapshots(payload))
                if path == "/api/penalty":
                    return _json(start_response, "200 OK", app.apply_penalty(
                        payload.get("name", ""), payload.get("points", 0),
                        payload.get("reason", "")))
                reply = app.command_reply(
                    str(payload.get("player_id") or ""),
                    str(payload.get("name") or ""),
                    str(payload.get("text") or ""),
                )
                return _json(start_response, "200 OK", {"reply": reply})
        return _json(start_response, "404 Not Found", {"error": "not found"})
    except app.AuthError as exc:
        return _json(start_response, "401 Unauthorized", {"error": str(exc)})
    except (ValueError, json.JSONDecodeError) as exc:
        return _json(start_response, "400 Bad Request", {"error": str(exc)})
