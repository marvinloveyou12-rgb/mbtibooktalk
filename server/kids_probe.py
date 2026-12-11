"""국립어린이청소년도서관 사서추천도서 페이지 구조 조사 (임시).

서버가 시작될 때 한 번 페이지를 읽고, 목록이 어떻게 그려지는지(HTML 안에 있는지,
어떤 요청으로 불러오는지)를 로그로 남긴다. 구조를 확인한 뒤 수집기로 바꾼다.
"""

import re
import threading

import httpx

URL = "https://nlcy.go.kr/NLCY/contents/C10600000000.do"
UA = "Mozilla/5.0 (compatible; MBTIBookTalk/1.0; +https://huggingface.co/spaces/dongle0516/mbtibooktalk)"


def _out(tag: str, text: str, width: int = 900) -> None:
    text = re.sub(r"\s+", " ", text)
    for i in range(0, min(len(text), width * 6), width):
        print(f"[kids-probe] {tag} {i // width}: {text[i:i + width]}", flush=True)


def probe() -> None:
    try:
        r = httpx.get(URL, headers={"User-Agent": UA}, timeout=20, follow_redirects=True)
    except Exception as e:
        print(f"[kids-probe] 접속 실패: {e!r}", flush=True)
        return
    html = r.text
    print(f"[kids-probe] status={r.status_code} len={len(html)} final={r.url}", flush=True)
    print(f"[kids-probe] previewThumbnail={html.count('previewThumbnail')} "
          f"자료상세보기={html.count('자료상세보기')} 더보기={html.count('더보기')}", flush=True)

    for m in sorted(set(re.findall(r'<form[^>]*>', html)))[:8]:
        _out("form", m, 400)
    for m in sorted(set(re.findall(r'<script[^>]+src="([^"]+)"', html)))[:30]:
        print(f"[kids-probe] script {m}", flush=True)
    calls = sorted(set(re.findall(r'(?:onclick|href)="([^"]*(?:javascript|fn|\.do)[^"]*)"', html)))
    for m in calls[:40]:
        print(f"[kids-probe] call {m[:200]}", flush=True)
    urls = sorted(set(re.findall(r'["\'](/NLCY/[^"\']+?\.do[^"\']*)["\']', html)))
    for m in urls[:40]:
        print(f"[kids-probe] url {m[:200]}", flush=True)
    for m in sorted(set(re.findall(r'(?:url|ajax|\$\.post|\$\.get|fetch)\s*[:(]\s*["\']([^"\']+)["\']', html)))[:30]:
        print(f"[kids-probe] ajax {m[:200]}", flush=True)

    i = html.find("previewThumbnail")
    if i >= 0:
        start = html.rfind("<li", 0, i)
        start = start if start >= 0 and i - start < 3000 else max(0, i - 1500)
        _out("item", html[start:start + 4500])
    j = html.find("더보기")
    if j >= 0:
        _out("more", html[max(0, j - 700):j + 300], 1000)

    # 인라인 스크립트 중 목록·검색 관련 부분
    for s in re.findall(r"<script[^>]*>(.*?)</script>", html, flags=re.S):
        if any(k in s for k in ("C10600000000", "recom", "Recom", "more", "fnSearch", "pageIndex", "ajax")):
            _out("script", s, 900)


def start() -> None:
    threading.Thread(target=probe, daemon=True).start()
