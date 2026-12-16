import fcntl
import json
import logging
import sqlite3
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

from sources import SOURCES
import draft_worker
import planning_worker
import semiconductor_worker
import public_feeds
import card_admin

ROOT = Path(__file__).resolve().parent
SEOUL = ZoneInfo("Asia/Seoul")
SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    source TEXT PRIMARY KEY, checked TEXT NOT NULL, error TEXT, items TEXT
);
CREATE TABLE IF NOT EXISTS seen (
    source TEXT NOT NULL, url TEXT NOT NULL, PRIMARY KEY(source, url)
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, data TEXT NOT NULL
);
"""


def now():
    return datetime.now(SEOUL)


def next_check(moment):
    following = moment.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    if following.hour < 9:
        return following.replace(hour=9)
    if following.hour > 21:
        return (following + timedelta(days=1)).replace(hour=9)
    return following


def database(root):
    db = sqlite3.connect(root / "newsroom.sqlite3")
    db.executescript(SCHEMA)
    return db


def record(db, group, name, items, error, checked):
    if error:
        db.execute("""
            INSERT INTO snapshots VALUES (?, ?, ?, NULL)
            ON CONFLICT(source) DO UPDATE SET checked=excluded.checked, error=excluded.error
        """, (name, checked, error))
        return

    previous = db.execute("SELECT items FROM snapshots WHERE source=?", (name,)).fetchone()
    seeded = previous is not None and previous[0] is not None
    for item in items:
        cursor = db.execute("INSERT OR IGNORE INTO seen VALUES (?, ?)", (name, item["url"]))
        if seeded and cursor.rowcount:
            event = {"group": group, "source": name, **item, "detected_at": checked}
            db.execute("INSERT INTO events(data) VALUES (?)", (json.dumps(event, ensure_ascii=False),))
    db.execute("INSERT OR REPLACE INTO snapshots VALUES (?, ?, NULL, ?)",
               (name, checked, json.dumps(items, ensure_ascii=False)))


def export_events(db, root):
    path = root / "new-items.jsonl"
    expected = "".join(line + "\n" for line, in db.execute("SELECT data FROM events ORDER BY id")).encode()
    current = path.read_bytes() if path.exists() else b""
    if expected.startswith(current):
        with path.open("ab") as output:
            output.write(expected[len(current):])
    else:
        temporary = path.with_suffix(".tmp")
        temporary.write_bytes(expected)
        temporary.replace(path)


def collect(source):
    group, name, _, read = source
    try:
        unique = {item["url"]: item for item in read()}
        if not unique:
            raise ValueError("공개 응답에서 게시물 목록을 찾지 못했습니다.")
        items = sorted(unique.values(), key=lambda item: item["published"], reverse=True)
        return group, name, items, None
    except Exception as error:
        return group, name, [], str(error) or type(error).__name__


def scan(root=ROOT):
    with (root / ".scan.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with ThreadPoolExecutor(max_workers=len(SOURCES)) as pool:
            results = list(pool.map(collect, SOURCES))
        checked = now().isoformat()
        with closing(database(root)) as db:
            with db:
                for result in results:
                    record(db, *result, checked)
            export_events(db, root)
        for _, name, items, error in results:
            print(name, error or f"{len(items)}건", flush=True)


def schedule():
    while True:
        deadline = next_check(now())
        while now() < deadline:
            threading.Event().wait(max(0, (deadline - now()).total_seconds()))
        try:
            scan()
        except Exception:
            logging.exception("수집 실패")


def status():
    with closing(database(ROOT)) as db:
        snapshots = {name: (checked, error, items)
                     for name, checked, error, items in db.execute("SELECT * FROM snapshots")}
        events = [json.loads(data) for data, in db.execute("SELECT data FROM events ORDER BY id DESC LIMIT 100")]
        count = db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    sources = []
    for group, name, url, _ in SOURCES:
        checked, error, items = snapshots.get(name, (None, None, None))
        sources.append(dict(group=group, name=name, url=url, checked=checked,
                            error=error, items=json.loads(items) if items else []))
    return dict(next_check=next_check(now()).isoformat(), sources=sources, events=events, count=count)


class Handler(BaseHTTPRequestHandler):
    def do_PUT(self):
        if not card_admin.handle(self):
            self.send_error(404)

    do_DELETE = do_PUT

    def do_POST(self):
        if card_admin.handle(self):
            return
        if self.path not in {"/planning.json", "/drafts.json"}:
            self.send_error(404)
            return
        origin = self.headers.get("Origin")
        if origin and origin.split("://", 1)[-1] != self.headers.get("Host"):
            if self.headers.get("Sec-Fetch-Site") != "same-origin":
                self.send_error(403)
                return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 2048 or self.headers.get_content_type() != "application/json":
                raise ValueError("잘못된 취재 요청")
            data = json.loads(self.rfile.read(size))
            if self.path == "/planning.json":
                planning_worker.enqueue(data["draft_id"])
            else:
                current = status()
                candidates = [item for source in current["sources"] if source["group"] == "소셜·블로그"
                              for item in source["items"]]
                candidates.extend(item for item in current["events"] if item["group"] == "소셜·블로그")
                item = next((item for item in candidates if item["url"] == data["url"]), None)
                if item is None:
                    raise ValueError("수집한 소셜·블로그 글을 찾지 못했습니다.")
                draft_worker.enqueue(item)
        except (TypeError, KeyError, ValueError) as error:
            self.send_error(400, explain=str(error))
            return
        self.send_response(202)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if card_admin.handle(self):
            return
        if self.path.split("?", 1)[0] in {"/", "/home.html", "/newsroom", "/index.html"}:
            page = "index.html" if self.path in {"/newsroom", "/index.html"} else "home.html"
            data = (ROOT / page).read_bytes()
            content_type = "text/html; charset=utf-8"
        elif self.path == "/semiconductor-monitor.json":
            snapshot = ROOT.parent / "work/semiconductor-monitor/latest.json"
            data = json.dumps(semiconductor_worker.ranked_data(json.loads(snapshot.read_bytes())),
                              ensure_ascii=False).encode()
            content_type = "application/json; charset=utf-8"
        elif self.path in {"/fonts/MaruBuri-Regular.woff2", "/fonts/MaruBuri-SemiBold.woff2",
                          "/fonts/MaruBuri-Bold.woff2"}:
            data = (ROOT / self.path.lstrip("/")).read_bytes()
            content_type = "font/woff2"
        elif self.path == "/cover-wafer.png":
            data = (ROOT / "cover-wafer.png").read_bytes()
            content_type = "image/png"
        elif self.path == "/journalist.json":
            data = (ROOT / "journalist.json").read_bytes()
            content_type = "application/json; charset=utf-8"
        elif self.path == "/status.json":
            data = json.dumps(status(), ensure_ascii=False).encode()
            content_type = "application/json; charset=utf-8"
        elif self.path == "/planning.json":
            data = json.dumps(planning_worker.listing(), ensure_ascii=False).encode()
            content_type = "application/json; charset=utf-8"
        elif self.path.startswith("/planning-media/"):
            parts = self.path.split("/")
            if len(parts) != 4 or not planning_worker.ID.fullmatch(parts[2]) or parts[3] != "operating-profit.svg":
                self.send_error(404)
                return
            path = planning_worker.ARTICLES / parts[2] / parts[3]
            if not path.is_file():
                self.send_error(404)
                return
            data = path.read_bytes()
            content_type = "image/svg+xml"
        elif self.path == "/drafts.json":
            data = json.dumps({"drafts": draft_worker.drafts(), "counts": draft_worker.worker_counts(), "manual": draft_worker.manual_status()},
                              ensure_ascii=False).encode()
            content_type = "application/json; charset=utf-8"
        elif self.path in {"/fixtures/investment.txt", "/fixtures/dividend.txt"}:
            data = draft_worker.FIXTURES["http://127.0.0.1:8080" + self.path].read_bytes()
            content_type = "text/plain; charset=utf-8"
        elif self.path == "/new-items.jsonl":
            path = ROOT / "new-items.jsonl"
            data = path.read_bytes() if path.exists() else b""
            content_type = "application/x-ndjson; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def self_test():
    with tempfile.TemporaryDirectory() as directory, closing(database(Path(directory))) as db:
        root = Path(directory)
        old = {"title": "기준 글", "published": "2026-12-14", "url": "https://example.com/baseline"}
        new = {"title": "시험 글", "published": "2026-12-14", "url": "https://example.com/test"}
        checked = now().isoformat()
        for items, error in [([old], None), ([new, old], None), ([], "시간 초과"), ([new, old], None)]:
            with db:
                record(db, "시험", "시험 출처", items, error, checked)
            export_events(db, root)
            assert json.loads(db.execute("SELECT items FROM snapshots").fetchone()[0])
        events = [json.loads(line) for line in (root / "new-items.jsonl").read_text().splitlines()]
        assert len(events) == 1 and events[0]["url"] == new["url"]
    assert next_check(datetime(2026, 12, 14, 20, 1, tzinfo=SEOUL)).hour == 21
    assert next_check(datetime(2026, 12, 14, 21, tzinfo=SEOUL)).isoformat() == "2026-12-15T09:00:00+09:00"
    print("중복 방지 시험 통과: 같은 시험 글을 두 번 읽어 JSONL에 1건만 저장했습니다.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    elif sys.argv[1:] == ["--once"]:
        scan()
    else:
        with ThreadingHTTPServer(("0.0.0.0", 8080), Handler) as server:
            threading.Thread(target=schedule, daemon=True).start()
            threading.Thread(target=draft_worker.watch, name="article-drafts", daemon=True).start()
            threading.Thread(target=planning_worker.watch, name="planning-research", daemon=True).start()
            threading.Thread(target=semiconductor_worker.watch, name="semiconductor-monitor", daemon=True).start()
            threading.Thread(target=public_feeds.watch, name="public-news-feeds", daemon=True).start()
            server.serve_forever()
