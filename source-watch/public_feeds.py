"""Refresh the public headlines without exporting the newsroom's private records."""
import json
import logging
import re
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from html import unescape
from pathlib import Path
from urllib.request import Request, urlopen

from semiconductor_worker import domestic_coverage, get, lead_key, now, ranked_data, search, write_json

SITE = Path("/workspace/newsroom-public")
STATE = Path(__file__).resolve().parent.parent / "work/semiconductor-monitor/public-feeds-state.json"
AUTHOR = "https://media.naver.com/journalist/016/80148"
CLIPPING_TERMS = (
    "삼성전자", "SK하이닉스", "LG이노텍", "LG디스플레이", "삼성디스플레이",
    "반도체", "HBM", "낸드", "D램", "엔비디아", "오픈AI",
)
CHIP_CONTEXT = re.compile(
    r"반도체|HBM\w*|낸드|NAND|D\s*램|디램|DRAM|파운드리|웨이퍼|팹(?:리스)?|기판|"
    r"첨단\s*패키징|AI\s*(?:칩|가속기)|GPU|메모리\s*(?:칩|공급|가격)|고대역폭\s*메모리", re.I
)
TERM_PATTERN = re.compile(
    "|".join(re.escape(term) for term in CLIPPING_TERMS)
    + r"|Samsung\s+Electronics|SK\s+hynix|LG\s+Innotek|LG\s+Display|Samsung\s+Display|"
      r"semiconductors?|NAND|DRAM|NVIDIA|OpenAI|D\s*램|디램", re.I
)
CLIPPING = [
    ("국내 메모리", '(반도체 OR HBM OR 낸드 OR D램) when:1d', "ko", "KR"),
    ("국내 삼성·하이닉스", '(삼성전자 OR SK하이닉스) (반도체 OR HBM OR 낸드 OR D램) when:1d', "ko", "KR"),
    ("국내 기판·디스플레이 공급망", '(LG이노텍 OR LG디스플레이 OR 삼성디스플레이) (반도체 OR 기판 OR 패키징) when:1d', "ko", "KR"),
    ("국내 AI 반도체", '(엔비디아 OR 오픈AI) (반도체 OR HBM OR AI칩 OR 가속기) when:1d', "ko", "KR"),
    ("국내 반도체 단독", '단독 (반도체 OR HBM OR 낸드 OR D램) when:1d', "ko", "KR"),
]


def relevant_clipping(title):
    return bool(TERM_PATTERN.search(title) and (
        CHIP_CONTEXT.search(title) or re.search(r"\b(?:semiconductor\w*|NAND|DRAM)\b", title, re.I)
    ))


def author_articles():
    markup = get(AUTHOR).decode()
    if "박지영 기자" not in markup:
        raise ValueError("기자 프로필 확인 실패")
    items = {}
    pattern = (r'<a href="(https://n\.news\.naver\.com/article/016/\d+)[^"]*"[^>]*>'
               r'(?:(?!</a>).)*?<span class="press_edit_news_title">(.*?)</span>'
               r'(?:(?!</a>).)*?<b>(\d{4}\.\d{2}\.\d{2})\.</b>')
    for url, title, stamp in re.findall(pattern, markup, re.S):
        items[url] = {"url": url, "title": unescape(re.sub(r"<[^>]+>", "", title)),
                      "date": stamp.replace(".", "-"), "publisher": "헤럴드경제 · 박지영 기자"}
    if not items:
        raise ValueError("기사 목록 확인 실패")
    return sorted(items.values(), key=lambda item: (item["date"], item["url"]), reverse=True)[:30]


def clipping_articles():
    with ThreadPoolExecutor(max_workers=len(CLIPPING)) as pool:
        results = list(pool.map(search, CLIPPING))
    if not any(status[1] == "색인 확인" for status, _ in results):
        raise ValueError("국내 보도 검색 응답 확인 실패")
    items = {}
    start = now() - timedelta(hours=24)
    for _, rows in results:
        for row in rows:
            if (not row.get("title") or not row.get("url") or not domestic_coverage(row)
                    or not relevant_clipping(row["title"])):
                continue
            try:
                stamp = parsedate_to_datetime(row["indexed_at"])
            except (ValueError, TypeError):
                continue
            if stamp.tzinfo is None or not start <= stamp <= now():
                continue
            items[lead_key(row["url"])] = {
                "title": row["title"], "url": row["url"], "date": stamp.isoformat(),
                "publisher": row.get("publisher") or "", "exclusive": bool(re.match(r"^\s*\[\s*단독\s*\]", row["title"]))
            }
    return sorted(items.values(), key=lambda item: (item["exclusive"], datetime.fromisoformat(item["date"])),
                  reverse=True)[:30]


def public_monitor():
    snapshot = STATE.with_name("latest.json")
    data = ranked_data(json.loads(snapshot.read_text(encoding="utf-8")))
    rows = []
    for item in data["sources_ranked"]:
        if item.get("source_kind") != "primary" or not item["url"].startswith(("https://", "http://")):
            continue
        rows.append({
            "title": item["title"], "url": item["url"], "priority": item["priority"],
            "claim": item.get("claim") or "",
            "date": item.get("published_at") or item.get("accepted_at") or "",
            "publisher": item.get("query") or "",
            "verification": item.get("verification") or "공개 게시물 · 주장 검증 별도",
            "new": bool(item.get("new")),
        })
    return {"items": rows, "checked_at": data["checked_at"], "new_count": sum(row["new"] for row in rows),
            "error": None}


def refresh(force=False):
    if not (SITE / "index.html").exists():
        return
    stamp = now()
    slot = stamp.strftime("%Y%m%d-%H")
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    refresh_clipping = force or state.get("slot") != slot
    data_path = SITE / "headlines.json"
    results = json.loads(data_path.read_text()) if data_path.exists() else {}
    previous_monitor = results.get("monitor")
    feeds = (("author", author_articles), ("clipping", clipping_articles))
    for name, fetch in feeds if refresh_clipping else ():
        try:
            entries = fetch()
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            results.setdefault(name, {"items": [], "new_count": 0})["error"] = str(error)
            continue
        history = state.setdefault("seen", {})
        previous = set(history.get(name, []))
        for row in entries:
            row["new"] = name in history and lead_key(row["url"]) not in previous
        history[name] = sorted(previous | {lead_key(row["url"]) for row in entries})
        results[name] = {"items": entries, "new_count": sum(row["new"] for row in entries),
                         "checked_at": stamp.isoformat(), "error": None}
    try:
        results["monitor"] = public_monitor()
    except (OSError, ValueError, KeyError) as error:
        results.setdefault("monitor", {"items": [], "new_count": 0})["error"] = str(error)
    if not refresh_clipping and results["monitor"] == previous_monitor and not state.get("pending_publish"):
        return
    state["pending_publish"] = True
    write_json(STATE, state)
    results["checked_at"] = stamp.isoformat()
    write_json(data_path, results)
    worker_marker = SITE.parent / "work" / ".semiradar-worker-active"
    if worker_marker.exists():
        password = (worker_marker.parent / ".card-admin-password").read_text().strip()
        request = Request(
            "https://semiradar.gltr-ous.us/headlines.json",
            data=data_path.read_bytes(), method="PUT",
            headers={"Authorization": f"Bearer {password}", "Content-Type": "application/json",
                     "User-Agent": "curl/8.0"},
        )
        with urlopen(request, timeout=30) as response:
            if response.status != 204:
                raise OSError(f"공개 뉴스 피드 동기화 응답 {response.status}")
    else:
        subprocess.run(["lab-publish", "semiradar", str(SITE)], check=True, timeout=60)
    state["slot"] = slot
    state.pop("pending_publish", None)
    write_json(STATE, state)


def watch():
    while True:
        try:
            refresh()
        except Exception:
            logging.exception("공개 홈페이지 기사 목록 갱신 실패")
        current = now()
        following = current.replace(second=0, microsecond=0) + timedelta(minutes=1)
        threading.Event().wait(max(0, (following - now()).total_seconds()))


if __name__ == "__main__":
    refresh(force=True)
