"""검색·조회 통계 저장소 — 관리자 페이지의 '검색 통계'에 쓰인다.

무엇을 남기나
- 검색: AI 사서 질문, 유형 방 AI 맞춤 추천 요청, 어린이 AI 길잡이 질문, 어린이 도서 검색·필터,
  추천 등록용 도서 검색
- 조회: 유형 방 책 상세를 연 것, 어린이 도서 상세를 연 것

검색어는 앞 100자만, 사람을 알아볼 수 있는 값(IP, 사용자 키)은 저장하지 않는다.
날짜별·주제별 집계(daily)는 계속 쌓이고, 원본 기록(events)은 최근 MAX_EVENTS건만 둔다.

저장: 로컬 파일 + 비공개 HF Dataset(community_store와 같은 저장소)의 search_stats.json.
GitHub data 브랜치는 공개 저장소라 검색어를 올리지 않는다.
"""
import csv
import io
import json
import os
import re
import threading
import time
from collections import Counter
from datetime import datetime, timedelta

from . import community_store as _cs

FILE = "search_stats.json"
MAX_EVENTS = int(os.getenv("STATS_MAX_EVENTS", "30000"))
SYNC_SECONDS = int(os.getenv("STATS_SYNC_SECONDS", "300"))
DEDUP_SECONDS = 20  # 같은 검색이 필터만 바꿔 연달아 올 때 한 번으로 센다

SOURCES = {
    "librarian": "AI 사서 질문",
    "recommend": "AI 맞춤 추천",
    "kids_ask": "어린이 AI 길잡이",
    "kids_search": "어린이 도서 검색",
    "book_search": "도서 검색(추천 등록)",
    "view_book": "책 상세 조회",
    "view_lib": "사서 답변 속 책 조회",
    "view_kids": "어린이 도서 조회",
}
VIEW_SOURCES = {"view_book", "view_kids", "view_lib"}

# 주제 분류 — 앞에 있는 주제가 동점일 때 이긴다
TOPICS: list[tuple[str, tuple[str, ...]]] = [
    ("심리·마음", ("심리", "우울", "불안", "위로", "감정", "마음", "스트레스", "번아웃", "힐링", "외로", "상처",
                "자존감", "공감", "관계", "친구", "고민", "행복", "슬픔", "화해", "가족")),
    ("경제·경영", ("경제", "돈", "투자", "주식", "경영", "마케팅", "재테크", "부자", "창업", "금융", "용돈")),
    ("진로·공부", ("진로", "직업", "공부", "입시", "시험", "습관", "자기계발", "성공", "리더십", "취업", "꿈",
                "목표", "시간 관리", "독서법", "글쓰기")),
    ("과학·기술", ("과학", "우주", "공룡", "곤충", "동물", "식물", "인공지능", "ai", "컴퓨터", "코딩", "수학",
                "로봇", "기술", "의학", "몸", "뇌", "물리", "화학", "생물", "발명", "기술과학", "자연과학")),
    ("환경·자연", ("환경", "기후", "자연", "생태", "지구", "탄소", "쓰레기", "바다", "숲", "날씨")),
    ("역사·사회", ("역사", "근현대", "전쟁", "사회", "정치", "법", "인권", "문화", "세계", "나라", "민주",
                "차별", "평화", "독립", "조선", "사회과학", "다문화")),
    ("철학·인문", ("철학", "인문", "종교", "윤리", "생각", "삶", "죽음", "고전", "의미")),
    ("예술·취미", ("예술", "미술", "음악", "여행", "요리", "운동", "스포츠", "취미", "영화", "사진", "디자인",
                "춤", "만들기")),
    ("그림책·유아", ("그림책", "유아", "아기", "잠자리", "6살", "7살", "5살", "4살", "어린이집", "유치원")),
    ("문학", ("소설", "시집", "에세이", "동화", "문학", "판타지", "추리", "미스터리", "로맨스", "웹소설", "sf",
            "단편", "장편", "작가", "모험", "이야기")),
]
TOPIC_NAMES = [t for t, _ in TOPICS] + ["기타"]
_KIDS_SUBJECT_TOPIC = {"문학": "문학", "자연과학": "과학·기술", "기술과학": "과학·기술",
                       "사회과학": "역사·사회", "역사": "역사·사회", "예술": "예술·취미",
                       "철학": "철학·인문", "종교": "철학·인문", "언어": "진로·공부"}

_lock = threading.RLock()
_state: dict = {"events": [], "daily": {}}
_dirty = False
_remote_ready = False
_recent: dict[tuple, float] = {}
_status = {"last_sync": None, "last_error": None, "loaded_from": None}


def classify(text: str, subject: str = "") -> str:
    if subject and subject in _KIDS_SUBJECT_TOPIC:
        return _KIDS_SUBJECT_TOPIC[subject]
    t = (text or "").lower()
    if not t.strip():
        return "기타"
    best, best_n = "기타", 0
    for name, words in TOPICS:
        n = sum(1 for w in words if w in t)
        if n > best_n:
            best, best_n = name, n
    return best


def normalize(q: str) -> str:
    return re.sub(r"\s+", " ", (q or "").strip()).lower()


def _clip(v, n: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def record(src: str, q: str = "", *, mbti: str = "", age: str = "", subject: str = "",
           title: str = "", author: str = "", results: int | None = None, now: datetime | None = None) -> bool:
    """한 건 기록. 저장했으면 True (짧은 시간 안의 같은 기록은 건너뜀)."""
    global _dirty
    if src not in SOURCES:
        return False
    q, title = _clip(q, 100), _clip(title, 150)
    if not (q or title or age or subject):
        return False
    mbti = _clip(mbti, 4).upper()
    age, subject, author = _clip(age, 20), _clip(subject, 20), _clip(author, 80)
    now = now or datetime.now(_cs._KST)
    key = (src, normalize(q), normalize(title), age, subject, mbti)
    mono = time.monotonic()
    with _lock:
        if mono - _recent.get(key, -1e9) < DEDUP_SECONDS:
            return False
        _recent[key] = mono
        if len(_recent) > 2000:
            for k in [k for k, t in _recent.items() if mono - t > DEDUP_SECONDS]:
                _recent.pop(k, None)
        topic = classify(f"{q} {title}", subject)
        ev = {"at": now.isoformat(timespec="seconds"), "src": src, "topic": topic}
        for k, v in (("q", q), ("title", title), ("author", author), ("mbti", mbti),
                     ("age", age), ("subject", subject)):
            if v:
                ev[k] = v
        if results is not None:
            ev["n"] = int(results)
        _state["events"].append(ev)
        if len(_state["events"]) > MAX_EVENTS:
            del _state["events"][: len(_state["events"]) - MAX_EVENTS]
        day = _state["daily"].setdefault(now.strftime("%Y-%m-%d"), {"src": {}, "topic": {}})
        day["src"][src] = day["src"].get(src, 0) + 1
        day["topic"][topic] = day["topic"].get(topic, 0) + 1
        _dirty = True
    _write_local_soon()
    return True


# ── 통계 ─────────────────────────────────────────────────────
def _range(days: int, now: datetime) -> tuple[str, str]:
    to = now.strftime("%Y-%m-%d")
    if days <= 0:
        with _lock:
            first = min(_state["daily"]) if _state["daily"] else to
        return first, to
    return (now - timedelta(days=days - 1)).strftime("%Y-%m-%d"), to


def _src_ok(src: str, want: str) -> bool:
    if not want:
        return True
    if want == "search":
        return src not in VIEW_SOURCES
    if want == "view":
        return src in VIEW_SOURCES
    return src == want


def summary(days: int = 30, src: str = "", now: datetime | None = None) -> dict:
    now = now or datetime.now(_cs._KST)
    start, end = _range(days, now)
    with _lock:
        daily_raw = {d: v for d, v in _state["daily"].items() if start <= d <= end}
        events = [e for e in _state["events"] if start <= e["at"][:10] <= end and _src_ok(e["src"], src)]
    events.sort(key=lambda e: e["at"])

    # 날짜별 — 빈 날도 0으로 채운다
    daily = []
    d = datetime.strptime(start, "%Y-%m-%d")
    last = datetime.strptime(end, "%Y-%m-%d")
    by_src, by_topic = Counter(), Counter()
    while d <= last:
        key = d.strftime("%Y-%m-%d")
        v = daily_raw.get(key, {"src": {}, "topic": {}})
        s = sum(n for k, n in v["src"].items() if k not in VIEW_SOURCES and _src_ok(k, src))
        w = sum(n for k, n in v["src"].items() if k in VIEW_SOURCES and _src_ok(k, src))
        daily.append({"date": key, "search": s, "view": w})
        for k, n in v["src"].items():
            if _src_ok(k, src):
                by_src[k] += n
        d += timedelta(days=1)
    # 주제는 출처 필터가 있으면 원본 기록에서, 없으면 날짜별 집계에서 센다
    if src:
        by_topic.update(e["topic"] for e in events)
    else:
        for v in daily_raw.values():
            by_topic.update(v["topic"])

    searches = [e for e in events if e["src"] not in VIEW_SOURCES and e.get("q")]
    views = [e for e in events if e["src"] in VIEW_SOURCES and e.get("title")]

    qs: dict[str, dict] = {}
    for e in searches:
        k = normalize(e["q"])
        it = qs.setdefault(k, {"q": e["q"], "count": 0, "topic": e["topic"], "last": e["at"],
                               "sources": Counter(), "zero": 0})
        it["count"] += 1
        it["last"] = max(it["last"], e["at"])
        it["sources"][e["src"]] += 1
        if e.get("n") == 0:
            it["zero"] += 1
    top_queries = sorted(qs.values(), key=lambda x: (x["count"], x["last"]), reverse=True)[:50]
    for it in top_queries:
        it["sources"] = [SOURCES[s] for s, _ in it["sources"].most_common()]

    bs: dict[str, dict] = {}
    for e in views:
        k = normalize(e["title"]) + "|" + normalize(e.get("author", ""))
        it = bs.setdefault(k, {"title": e["title"], "author": e.get("author", ""), "count": 0,
                               "topic": e["topic"], "last": e["at"], "src": SOURCES[e["src"]],
                               "mbti": Counter(), "age": e.get("age", "")})
        it["count"] += 1
        it["last"] = max(it["last"], e["at"])
        if e.get("mbti"):
            it["mbti"][e["mbti"]] += 1
    top_books = sorted(bs.values(), key=lambda x: -x["count"])[:50]
    for it in top_books:
        it["mbti"] = [m for m, _ in it["mbti"].most_common(3)]

    topic_queries: dict[str, list] = {}
    for it in sorted(qs.values(), key=lambda x: -x["count"]):
        lst = topic_queries.setdefault(it["topic"], [])
        if len(lst) < 5:
            lst.append(it["q"])

    hours = Counter(int(e["at"][11:13]) for e in events if len(e["at"]) >= 13)
    total_search = sum(x["search"] for x in daily)
    total_view = sum(x["view"] for x in daily)
    return {
        "range": {"from": start, "to": end, "days": len(daily)},
        "sources": SOURCES,
        "topics": TOPIC_NAMES,
        "totals": {"search": total_search, "view": total_view, "unique_queries": len(qs),
                   "zero_result": sum(1 for e in searches if e.get("n") == 0)},
        "daily": daily,
        "by_source": [[k, by_src[k]] for k in SOURCES if by_src.get(k)],
        "by_topic": by_topic.most_common(),
        "by_mbti": Counter(e["mbti"] for e in events if e.get("mbti")).most_common(),
        "by_age": Counter(e["age"] for e in events if e.get("age")).most_common(),
        "by_hour": [hours.get(h, 0) for h in range(24)],
        "top_queries": top_queries,
        "top_books": top_books,
        "topic_queries": topic_queries,
        "recent": list(reversed(events[-100:])),
        "kept_events": len(events),
        "status": {**_status, "ready": _remote_ready or not _cs.HF_TOKEN, "pending_upload": _dirty},
    }


def export_csv(days: int = 0, src: str = "", now: datetime | None = None) -> str:
    now = now or datetime.now(_cs._KST)
    start, end = _range(days, now)
    with _lock:
        events = [e for e in _state["events"] if start <= e["at"][:10] <= end and _src_ok(e["src"], src)]
    events.sort(key=lambda e: e["at"])
    buf = io.StringIO()
    buf.write("﻿")  # 엑셀에서 한글이 깨지지 않게
    w = csv.writer(buf)
    w.writerow(["일시", "날짜", "구분", "출처", "주제", "검색어", "도서명", "저자", "MBTI", "연령", "분야", "결과 수"])
    for e in events:
        w.writerow([e["at"], e["at"][:10], "조회" if e["src"] in VIEW_SOURCES else "검색", SOURCES.get(e["src"], e["src"]),
                    e["topic"], e.get("q", ""), e.get("title", ""), e.get("author", ""), e.get("mbti", ""),
                    e.get("age", ""), e.get("subject", ""), e.get("n", "")])
    return buf.getvalue()


# ── 저장 ─────────────────────────────────────────────────────
_write_timer: threading.Timer | None = None


def _path() -> str:
    return os.path.join(_cs.LOCAL_DIR, FILE)


def _write_local():
    global _write_timer
    with _lock:
        _write_timer = None
        payload = json.dumps(_state, ensure_ascii=False)
    try:
        os.makedirs(_cs.LOCAL_DIR, exist_ok=True)
        tmp = _path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(payload)
        os.replace(tmp, _path())
    except OSError as e:
        print(f"[stats] 로컬 저장 실패: {e}")


def _write_local_soon():
    """검색마다 파일을 쓰지 않도록 5초 모아서 쓴다."""
    global _write_timer
    with _lock:
        if _write_timer is None:
            _write_timer = threading.Timer(5.0, _write_local)
            _write_timer.daemon = True
            _write_timer.start()


def _merge(loaded: dict):
    """원격·로컬에서 읽은 기록과 지금 메모리에 쌓인 기록을 합친다(복원 전에 들어온 검색도 살린다)."""
    with _lock:
        seen = {(e["at"], e["src"], e.get("q"), e.get("title")) for e in _state["events"]}
        old = [e for e in loaded.get("events") or [] if (e.get("at"), e.get("src"), e.get("q"), e.get("title")) not in seen]
        _state["events"] = sorted(old + _state["events"], key=lambda e: e["at"])[-MAX_EVENTS:]
        for day, v in (loaded.get("daily") or {}).items():
            cur = _state["daily"].setdefault(day, {"src": {}, "topic": {}})
            for part in ("src", "topic"):
                for k, n in (v.get(part) or {}).items():
                    cur[part][k] = cur[part].get(k, 0) + n


def _load_local():
    try:
        with open(_path(), encoding="utf-8") as f:
            _merge(json.load(f))
        _status["loaded_from"] = "local"
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"[stats] 로컬 파일 읽기 실패: {e}")


def _load_remote() -> bool:
    from huggingface_hub import hf_hub_download
    from huggingface_hub import errors as hf_errors
    missing = tuple(c for c in (getattr(hf_errors, "EntryNotFoundError", None),
                                getattr(hf_errors, "RemoteEntryNotFoundError", None),
                                getattr(hf_errors, "RepositoryNotFoundError", None)) if c)
    try:
        p = hf_hub_download(_cs.DATA_REPO, FILE, repo_type="dataset", token=_cs.HF_TOKEN, force_download=True,
                            local_dir=os.path.join(_cs.LOCAL_DIR, ".remote"))
    except missing:
        return True
    with open(p, encoding="utf-8") as f:
        remote = json.load(f)
    # 로컬 파일은 같은 컨테이너에서 이미 원격 내용을 담고 있을 수 있으므로, 원격 + 이번 실행분만 남긴다
    with _lock:
        mine = {"events": list(_state["events"]), "daily": {}}
        for e in mine["events"]:
            day = mine["daily"].setdefault(e["at"][:10], {"src": {}, "topic": {}})
            day["src"][e["src"]] = day["src"].get(e["src"], 0) + 1
            day["topic"][e["topic"]] = day["topic"].get(e["topic"], 0) + 1
        _state["events"], _state["daily"] = [], {}
    _merge(remote)
    _merge(mine)
    _status["loaded_from"] = "remote"
    return True


def _upload():
    global _dirty
    from huggingface_hub import HfApi, CommitOperationAdd
    with _lock:
        if not _dirty:
            return
        payload = json.dumps(_state, ensure_ascii=False).encode("utf-8")
        _dirty = False
    try:
        HfApi(token=_cs.HF_TOKEN).create_commit(
            _cs.DATA_REPO, repo_type="dataset", operations=[CommitOperationAdd(FILE, payload)],
            commit_message=f"search stats {_cs._now()}")
        _status["last_sync"], _status["last_error"] = _cs._now(), None
    except Exception as e:
        with _lock:
            _dirty = True
        _status["last_error"] = f"{_cs._now()} {e}"
        print(f"[stats] 업로드 실패(다음 주기에 재시도): {e}")


def _sync_loop():
    global _remote_ready, _dirty
    while True:
        if not _remote_ready:
            try:
                had_events = bool(_state["events"])
                _remote_ready = _load_remote()
                _dirty = _dirty or had_events
            except Exception as e:
                _status["last_error"] = f"{_cs._now()} 복원 실패: {e}"
                print(f"[stats] 원격 복원 실패(재시도 예정): {e}")
        else:
            _upload()
        time.sleep(SYNC_SECONDS if _remote_ready else 30)


def start():
    # 로컬 파일은 컨테이너가 살아 있는 동안만 남는다. 원격이 있으면 원격이 기준.
    if _cs.HF_TOKEN:
        threading.Thread(target=_sync_loop, daemon=True).start()
    else:
        _load_local()


def flush():
    _write_local()
    if _cs.HF_TOKEN and _remote_ready:
        _upload()


def _reset_for_tests():
    global _dirty
    with _lock:
        _state["events"], _state["daily"] = [], {}
        _recent.clear()
        _dirty = False
