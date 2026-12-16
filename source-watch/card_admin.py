"""Authenticated card editor on the existing newsroom preview server."""
import hashlib
import hmac
import json
import mimetypes
import re
import sqlite3
import time
from contextlib import closing
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

WORKSPACE = Path(__file__).resolve().parent.parent
ASSETS = WORKSPACE / "newsroom-public" / "card-editor"
PASSWORD = WORKSPACE / "work" / ".card-admin-password"
SERVICE_KEY = WORKSPACE / "work" / ".card-service-key"
DATABASE = WORKSPACE / "work" / "card-admin.sqlite3"
MEDIA = re.compile(r"/admin/media/((?:image|png)-[a-f0-9-]{36})")
TYPES = {"image/png", "image/jpeg", "image/webp"}
STATIC = {"style.css", "editor.js", "handoff.js", "login.js", "starter.json", *(f"topic-{i}.jpg" for i in range(1, 5))}
MAX_MEDIA = 6 * 1024 * 1024


def send(handler, code=200, data=b"", content_type="text/plain; charset=utf-8", **headers):
    handler.send_response(code)
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(data)))
    for key, value in headers.items():
        handler.send_header(key.replace("_", "-"), value)
    handler.end_headers()
    if data:
        handler.wfile.write(data)


def asset(handler, name):
    content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    send(handler, data=(ASSETS / name).read_bytes(), content_type=content_type,
         Content_Security_Policy="default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'self' https://moondo.ai https://*.moondo.ai; form-action 'self'")


def authorized(handler, secret):
    cookies = SimpleCookie()
    try:
        cookies.load(handler.headers.get("Cookie", ""))
        expiry, signature = cookies["sr_cards"].value.split(".", 1)
        expected = hmac.new(secret, ("card-session-v2:" + expiry).encode(), hashlib.sha256).hexdigest()
        return int(expiry) > time.time() and hmac.compare_digest(expected, signature)
    except (KeyError, ValueError):
        return False


def read_body(handler, limit):
    size = int(handler.headers.get("Content-Length", "0"))
    if not 0 < size <= limit:
        raise ValueError("잘못된 요청 크기")
    return handler.rfile.read(size)


def handle(handler):
    path = urlsplit(handler.path).path
    method = handler.command
    if path.startswith("/card-editor/"):
        name = path.removeprefix("/card-editor/")
        if method == "GET" and name in STATIC:
            asset(handler, name)
        else:
            send(handler, 404)
        return True
    if path != "/admin" and not path.startswith("/admin/"):
        return False
    if not PASSWORD.is_file():
        send(handler, 503)
        return True
    secret = PASSWORD.read_bytes().strip()
    signing_key = SERVICE_KEY.read_bytes().strip() if SERVICE_KEY.exists() else secret
    origin = handler.headers.get("Origin")
    if method != "GET" and (
        not origin or (
            urlsplit(origin).netloc != handler.headers.get("Host")
            and handler.headers.get("Sec-Fetch-Site") != "same-origin"
        )
    ):
        send(handler, 403)
        return True
    cookie = "Path=/admin; HttpOnly; Secure; SameSite=None; Partitioned"
    try:
        if path == "/admin/login" and method == "GET":
            asset(handler, "login.html")
        elif path == "/admin/login" and method == "POST":
            fields = parse_qs(read_body(handler, 2048).decode())
            entered = fields.get("password", [""])[0].encode()
            if not hmac.compare_digest(entered, secret):
                send(handler, 401, "비밀번호를 확인해 주세요.".encode())
            else:
                expiry = str(int(time.time()) + 86400)
                signature = hmac.new(signing_key, ("card-session-v2:" + expiry).encode(), hashlib.sha256).hexdigest()
                signed = f"sr_cards={expiry}.{signature}; {cookie}; Max-Age=86400"
                if handler.headers.get("Accept") == "application/json":
                    send(handler, data=b'{"ok":true}', content_type="application/json", Set_Cookie=signed)
                else:
                    send(handler, 303, Location="/admin", Set_Cookie=signed)
        elif not authorized(handler, signing_key):
            if path == "/admin":
                send(handler, 303, Location="/admin/login")
            else:
                send(handler, 401)
        elif path == "/admin" and method == "GET":
            asset(handler, "editor.html")
        elif path == "/admin/logout" and method == "POST":
            send(handler, 303, Location="/admin/login", Set_Cookie=f"sr_cards=; {cookie}; Max-Age=0")
        else:
            with closing(sqlite3.connect(DATABASE)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS deck (id INTEGER PRIMARY KEY, data TEXT)")
                db.execute("CREATE TABLE IF NOT EXISTS media (id TEXT PRIMARY KEY, type TEXT, data BLOB)")
                if path == "/admin/deck" and method == "GET":
                    row = db.execute("SELECT data FROM deck WHERE id=1").fetchone()
                    send(handler, data=row[0].encode() if row else b"null", content_type="application/json")
                elif path == "/admin/deck" and method == "PUT":
                    raw = read_body(handler, 200000)
                    deck = json.loads(raw)
                    if (not isinstance(deck["title"], str) or not isinstance(deck["url"], str)
                            or len(deck["cards"]) != 4
                            or any(not isinstance(card["layers"], list) or len(card["layers"]) > 30
                                   for card in deck["cards"])):
                        raise ValueError("잘못된 카드 데이터")
                    db.execute("INSERT OR REPLACE INTO deck VALUES (1,?)", (raw.decode(),))
                    db.commit()
                    send(handler, 204)
                elif path == "/admin/deck" and method == "DELETE":
                    db.execute("DELETE FROM deck WHERE id=1")
                    db.commit()
                    send(handler, 204)
                elif media := MEDIA.fullmatch(path):
                    media_id = media[1]
                    if method == "GET":
                        resource = db.execute("SELECT type,data FROM media WHERE id=?", (media_id,)).fetchone()
                        if resource:
                            send(handler, data=resource[1], content_type=resource[0])
                        else:
                            send(handler, 404)
                    elif method == "PUT":
                        mime = handler.headers.get_content_type()
                        if mime not in TYPES or (media_id.startswith("png-") and mime != "image/png"):
                            send(handler, 415)
                        else:
                            db.execute("INSERT OR REPLACE INTO media VALUES (?,?,?)",
                                       (media_id, mime, read_body(handler, MAX_MEDIA)))
                            db.commit()
                            send(handler, 204)
                    else:
                        send(handler, 405)
                else:
                    send(handler, 404)
    except (ValueError, TypeError, KeyError):
        send(handler, 400)
    return True
