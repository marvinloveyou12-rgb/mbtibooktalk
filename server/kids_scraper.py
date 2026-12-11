"""국립어린이청소년도서관 사서추천도서 수집기.

https://nlcy.go.kr/NLCY/contents/C10600000000.do 목록을 연령 탭(schBdcode)별로 읽어
한 권당 하나의 레코드로 합친다. 공개 Open API가 없어서 화면 HTML을 읽는다.

- 목록에는 쪽 나눔이 없다: 연도를 주면 그해 전부, '전체연월'(schOpt2="-")이면 2007년부터 전부가 한 번에 온다
  (2026-12 진단: 유아 전체연월 509건·2MB·18초). 그래서 탭마다 한 번만 요청한다
- 전체연월이 비면 그 탭만 연도별로 다시 읽는다 (KIDS_YEARS: 0이면 사이트의 모든 연도)
- 요청 사이에 쉬어 간다 (KIDS_DELAY, 기본 1초)
- 결과는 JSON 파일로 저장하고 하루에 한 번 새로 고친다 (KIDS_REFRESH_HOURS, 기본 24)
- 페이지 구조가 바뀌어 한 권도 못 읽으면 이전 저장본을 그대로 쓴다
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import httpx
from bs4 import BeautifulSoup

BASE = "https://nlcy.go.kr"
LIST_URL = BASE + "/NLCY/contents/C10600000000.do"
UA = "Mozilla/5.0 (compatible; MBTIBookTalk/1.0; +https://huggingface.co/spaces/dongle0516/mbtibooktalk)"
CACHE_PATH = Path(os.getenv("KIDS_CACHE_PATH", "/tmp/kids_cache.json"))

# 탭 이름을 못 읽을 때 쓰는 기본값 (페이지의 탭 순서)
DEFAULT_AGES = {
    "_nlcy_normal0801": "유아",
    "_nlcy_normal0802": "초등 저학년",
    "_nlcy_normal0803": "초등 고학년",
    "_nlcy_normal0804": "청소년",
    "_nlcy_normal0805": "기타",
}

_REC_MONTH = re.compile(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*추천")
_DETAIL = re.compile(r"fnDetailSearch\(\s*'(\d+)'\s*,\s*'([^']*)'\s*,\s*'(.*?)'\s*,\s*'([0-9Xx]*)'")
_TAB = re.compile(r"fn_goCategoryList\('(_nlcy_normal\d+)'\)[^>]*>\s*(?:<[^>]+>\s*)*([^<]{1,20})<")


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_age_tabs(html: str) -> dict[str, str]:
    """연령 탭 코드 → 이름. 못 읽으면 기본값."""
    found = {code: _age_label(name) for code, name in _TAB.findall(html) if _clean(name)}
    return found or dict(DEFAULT_AGES)


def _age_label(name: str) -> str:
    """사이트는 '초등저학년'처럼 붙여 쓰기도 한다 → '초등 저학년'으로 맞춘다."""
    return re.sub(r"^초등\s*", "초등 ", _clean(name))


def parse_list(html: str) -> list[dict]:
    """목록 HTML → 책 레코드 목록."""
    soup = BeautifulSoup(html, "html.parser")
    books = []
    for li in soup.find_all("li"):
        head = li.find("div", class_="cate_head", recursive=False)
        tit = li.find("p", class_="tit")
        if not head or not tit:
            continue
        rec = {"title": _clean(tit.get_text())}
        img = head.find("img")
        rec["cover_path"] = (img.get("src") or "").strip() if img else ""
        m = _REC_MONTH.search(head.get_text(" "))
        rec["rec_month"] = f"{m.group(1)}-{int(m.group(2)):02d}" if m else ""

        fields = {}
        for row in li.find_all("li"):
            b, span = row.find("b"), row.find("span")
            if b and span:
                fields[_clean(b.get_text())] = _clean(span.get_text(" "))
        rec["subject"] = fields.get("주제구분", "")
        rec["librarian"] = fields.get("추천사서", "")
        rec["intro"] = fields.get("책소개", "")
        info = [p.strip() for p in fields.get("도서정보", "").split("|")]
        rec["author"] = info[0] if len(info) > 0 else ""
        rec["publisher"] = info[1] if len(info) > 1 else ""
        rec["year"] = info[2] if len(info) > 2 else ""

        btn = li.find("button", class_="btn_view")
        d = _DETAIL.search(btn.get("onclick", "")) if btn else None
        rec["id"] = d.group(1) if d else ""
        rec["view_type"] = d.group(2) if d else ""
        rec["isbn"] = d.group(4) if d else ""
        if not rec["id"]:
            rec["id"] = "t:" + re.sub(r"\W+", "", rec["title"])[:40]
        if rec["title"]:
            books.append(rec)
    return books


def merge(books_by_age: list[tuple[str, list[dict]]]) -> list[dict]:
    """여러 연령 탭에서 읽은 책을 id 기준으로 합친다 (연령은 모아서)."""
    out: dict[str, dict] = {}
    for age, books in books_by_age:
        for b in books:
            cur = out.get(b["id"])
            if cur is None:
                cur = {**b, "ages": []}
                out[b["id"]] = cur
            if age and age not in cur["ages"]:
                cur["ages"].append(age)
    return sorted(out.values(), key=lambda b: (b.get("rec_month", ""), b["id"]), reverse=True)


def parse_years(html: str) -> list[int]:
    """연도 선택 상자(recYear)의 연도들."""
    m = re.search(r'id="recYear"[^>]*>(.*?)</select>', html, re.S)
    return sorted({int(v) for v in re.findall(r'value="(\d{4})"', m.group(1))}, reverse=True) if m else []


def scrape(years: Optional[int] = None, *, get: Optional[Callable[[dict], str]] = None,
           delay: Optional[float] = None) -> dict:
    """사이트를 읽어 {"books": [...], "ages": {...}, "fetched_at": ...} 를 돌려준다."""
    years = int(os.getenv("KIDS_YEARS", "0")) if years is None else years
    delay = float(os.getenv("KIDS_DELAY", "1")) if delay is None else delay
    get = get or _fetch
    requests = failures = 0

    def fetch(params: dict) -> Optional[list[dict]]:
        nonlocal requests, failures
        if delay and requests:
            time.sleep(delay)
        requests += 1
        try:
            return parse_list(get(params))
        except Exception as e:
            failures += 1
            print(f"[kids] 읽기 실패 {params.get('schBdcode', '')} {params.get('schOpt2', '')}: {e!r}", flush=True)
            return None

    try:
        first = get({})
        requests += 1
    except Exception as e:          # 탭 목록을 못 읽어도 알려진 연령 코드로 계속
        failures += 1
        first = ""
        print(f"[kids] 첫 페이지 읽기 실패 → 기본 연령 탭 사용: {e!r}", flush=True)
    ages = parse_age_tabs(first)
    this_year = datetime.now().year
    site_years = parse_years(first) or list(range(this_year, 2006, -1))
    if years:
        site_years = site_years[:years]
    base = {"schM": "list", "schOpt3": "search"}
    collected: list[tuple[str, list[dict]]] = []
    for code, age in ages.items():
        if not years:
            books = fetch({**base, "schBdcode": code, "schOpt2": "-"})
            if books:
                collected.append((age, books))
                continue
        for y in site_years:        # 전체연월이 비었거나 연도 수를 정한 경우
            books = fetch({**base, "schBdcode": code, "schOpt2": f"{y}-", "ext2": "1"})
            if books:
                collected.append((age, books))
    books = merge(collected)
    months = sorted({b["rec_month"] for b in books if b.get("rec_month")})
    return {"books": books, "ages": ages, "fetched_at": datetime.now().isoformat(timespec="seconds"),
            "years": years or "전체", "range": f"{months[0]}~{months[-1]}" if months else "",
            "requests": requests, "failures": failures}

def _fetch(params: dict, tries: int = 3) -> str:
    """요청마다 새 연결 (도서관 서버가 재사용 연결을 끊는다). 끊기면 쉬었다가 다시."""
    for i in range(tries):
        try:
            r = httpx.get(LIST_URL, params=params, timeout=30, follow_redirects=True,
                          headers={"User-Agent": UA, "Connection": "close"})
            r.raise_for_status()
            return r.text
        except (httpx.TransportError, httpx.HTTPStatusError):
            if i == tries - 1:
                raise
            time.sleep(2 * (i + 1))
    return ""


def load_cache() -> Optional[dict]:
    try:
        return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_cache(data: dict) -> None:
    tmp = CACHE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CACHE_PATH)


def cache_age_hours(data: Optional[dict]) -> float:
    try:
        return (datetime.now() - datetime.fromisoformat(data["fetched_at"])).total_seconds() / 3600
    except Exception:
        return float("inf")


def refresh_if_stale(force: bool = False) -> Optional[dict]:
    """저장본이 오래됐으면 새로 읽는다. 실패하면 저장본을 그대로 돌려준다."""
    cached = load_cache()
    max_age = float(os.getenv("KIDS_REFRESH_HOURS", "24"))
    if cached and not force and cache_age_hours(cached) < max_age and cached.get("range"):
        return cached
    t0 = time.monotonic()
    try:
        data = scrape()
    except Exception as e:
        print(f"[kids] 수집 실패 → 저장본 사용: {e!r}", flush=True)
        return cached
    secs = time.monotonic() - t0
    if not data["books"]:
        print(f"[kids] 수집 결과 0권 (페이지 구조 변경 의심) → 저장본 사용 ({secs:.0f}s, 요청 {data['requests']}회)",
              flush=True)
        return cached
    save_cache(data)
    with_cover = sum(1 for b in data["books"] if b.get("cover_path"))
    with_isbn = sum(1 for b in data["books"] if b.get("isbn"))
    print(f"[kids] 수집 완료: {len(data['books'])}권 (표지 {with_cover}, ISBN {with_isbn}) "
          f"연령 {list(data['ages'].values())} 기간 {data.get('range', '')} ({data['years']}) {secs:.0f}s 요청 {data['requests']}회 실패 {data.get('failures', 0)}회", flush=True)
    return data


def diagnose(get: Optional[Callable[[dict], str]] = None, code: str = "_nlcy_normal0801") -> None:
    """목록 요청 방식별 결과 수를 로그로 남긴다 (페이지 넘김·월·전체연월 확인용, 책 내용은 남기지 않음)."""
    get = get or _fetch
    y = datetime.now().year
    base = {"schBdcode": code, "ext2": "1", "schOpt3": "search", "schM": "list"}
    variants = [
        ("연도-", {**base, "schOpt2": f"{y}-", "page": 1, "viewCount": 10}),
        ("연도- p2", {**base, "schOpt2": f"{y}-", "page": 2, "viewCount": 10}),
        ("연도- pageIndex2", {**base, "schOpt2": f"{y}-", "pageIndex": 2, "currentPage": 2, "pageNo": 2}),
        ("연도- view100", {**base, "schOpt2": f"{y}-", "page": 1, "viewCount": 100}),
        ("연도(대시없음)", {"schBdcode": code, "schOpt2": str(y), "schM": "list", "page": 1, "viewCount": 10}),
        ("연도-12", {**base, "schOpt2": f"{y}-12"}),
        ("연도-11", {**base, "schOpt2": f"{y}-11"}),
        ("전체연월", {**base, "schOpt2": "-", "ext2": ""}),
    ]
    for name, params in variants:
        t0 = time.monotonic()
        try:
            html = get(params)
        except Exception as e:
            print(f"[kids-diag] {name}: 실패 {e!r}", flush=True)
            continue
        books = parse_list(html)
        months = sorted({b.get("rec_month", "") for b in books})
        print(f"[kids-diag] {name}: {len(books)}권 고유 {len({b['id'] for b in books})} "
              f"월 {months[0] if months else '-'}~{months[-1] if months else '-'} ({len(months)}개월) "
              f"첫id {books[0]['id'] if books else '-'} {len(html)//1024}KB {time.monotonic()-t0:.1f}s", flush=True)
        if name == "연도-":
            for sel in ("recYear", "recMonth"):
                m = re.search(rf'id="{sel}"[^>]*>(.*?)</select>', html, re.S)
                vals = re.findall(r'value="([^"]*)"', m.group(1)) if m else []
                print(f"[kids-diag] {sel} 옵션: {vals[:40]}", flush=True)
            m = re.search(r'<(?:div|p|ul)[^>]*class="[^"]*pag[^"]*"[^>]*>.*?</(?:div|p|ul)>', html, re.S)
            snippet = re.sub(r"\s+", " ", m.group(0))[:700] if m else "(없음)"
            print(f"[kids-diag] 페이지 영역: {snippet}", flush=True)
            for fn in ("fn_egov_link_page", "fn_paging", "linkPage", "goPage", "fn_page"):
                i = html.find(fn)
                if i >= 0:
                    near = re.sub(r"\s+", " ", html[i:i + 300])
                    print(f"[kids-diag] {fn}: {near}", flush=True)
        time.sleep(1)
