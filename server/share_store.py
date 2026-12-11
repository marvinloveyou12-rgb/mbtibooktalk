"""네컷 이미지 임시 공유 — QR 코드·메일 링크로 휴대폰에 바로 보내기 위한 보관소.

- 이미지는 서버 임시 폴더에 24시간만 보관하고, 링크를 아는 사람만 볼 수 있다.
- 사진에는 얼굴이 담길 수 있으므로 오래 남기지 않는다(Space 재시작 때도 사라진다).
- JPEG만 받고, 크기·개수·IP별 업로드 횟수를 제한한다.

ENV
---
SHARE_DIR        : 보관 폴더 (기본: 시스템 임시 폴더/mbti-shares)
SHARE_TTL_HOURS  : 보관 시간 (기본 24)
"""

from __future__ import annotations

import io
import os
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

SHARE_DIR = Path(os.getenv("SHARE_DIR") or os.path.join(tempfile.gettempdir(), "mbti-shares"))
TTL_SEC = float(os.getenv("SHARE_TTL_HOURS", "24")) * 3600
MAX_BYTES = 3 * 1024 * 1024        # 이미지 한 장 최대 3MB
MAX_FILES = 500                     # 보관 개수 상한 (넘으면 오래된 것부터 지움)
PER_IP_PER_HOUR = 20                # IP당 시간당 업로드 횟수

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,32}$")
_lock = threading.Lock()
_uploads: dict[str, list[float]] = {}


class ShareError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _path(share_id: str) -> Optional[Path]:
    if not _ID_RE.match(share_id or ""):
        return None
    return SHARE_DIR / f"{share_id}.jpg"


def _cleanup(now: float) -> None:
    if not SHARE_DIR.exists():
        return
    files = sorted(SHARE_DIR.glob("*.jpg"), key=lambda p: p.stat().st_mtime)
    for p in files:
        if now - p.stat().st_mtime > TTL_SEC:
            p.unlink(missing_ok=True)
    files = [p for p in files if p.exists()]
    for p in files[: max(0, len(files) - MAX_FILES + 1)]:
        p.unlink(missing_ok=True)


def _check_rate(ip: str, now: float) -> None:
    with _lock:
        recent = [t for t in _uploads.get(ip, []) if now - t < 3600]
        if len(recent) >= PER_IP_PER_HOUR:
            raise ShareError(429, "잠시 후 다시 시도해 주세요. (업로드가 너무 잦아요)")
        recent.append(now)
        _uploads[ip] = recent
        if len(_uploads) > 5000:
            _uploads.clear()


def save(data: bytes, ip: str = "", now: Optional[float] = None) -> str:
    """JPEG 바이트를 저장하고 공유 id를 돌려준다."""
    now = time.time() if now is None else now
    if not data or len(data) > MAX_BYTES:
        raise ShareError(413, "이미지가 너무 커요 (최대 3MB).")
    if not (data[:3] == b"\xff\xd8\xff" and data[-2:] == b"\xff\xd9"):
        raise ShareError(400, "JPEG 이미지만 공유할 수 있어요.")
    _check_rate(ip or "-", now)
    SHARE_DIR.mkdir(parents=True, exist_ok=True)
    _cleanup(now)
    share_id = secrets.token_urlsafe(9)
    path = _path(share_id)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(data)
    os.utime(tmp, (now, now))
    tmp.replace(path)
    return share_id


def load(share_id: str, now: Optional[float] = None) -> Optional[bytes]:
    now = time.time() if now is None else now
    path = _path(share_id)
    if path is None or not path.exists():
        return None
    if now - path.stat().st_mtime > TTL_SEC:
        path.unlink(missing_ok=True)
        return None
    return path.read_bytes()


def qr_svg(url: str) -> bytes:
    """URL을 담은 QR 코드 SVG (Pillow 없이 동작)."""
    import qrcode
    import qrcode.image.svg

    img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage,
                      box_size=10, border=2,
                      error_correction=qrcode.constants.ERROR_CORRECT_M)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue()


def viewer_html(share_id: str, title: str = "MBTI Book Talk 네컷") -> str:
    """휴대폰에서 QR을 찍었을 때 열리는 페이지: 이미지 + 저장·공유 버튼."""
    img = f"/api/share/{share_id}.jpg"
    return f"""<!DOCTYPE html>
<html lang="ko"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>{title}</title>
<meta property="og:title" content="{title}"><meta property="og:image" content="{img}">
<style>
 body{{margin:0;font-family:-apple-system,"Noto Sans KR",sans-serif;background:#F7F7F2;color:#222;
      display:flex;flex-direction:column;align-items:center;padding:20px 16px 40px}}
 h1{{font-size:1.05rem;margin:4px 0 14px}}
 img{{width:100%;max-width:480px;border-radius:14px;box-shadow:0 6px 24px rgba(0,0,0,.15)}}
 .btns{{display:flex;gap:10px;width:100%;max-width:480px;margin-top:16px}}
 .btns a,.btns button{{flex:1;padding:14px;border-radius:50px;border:none;font-size:1rem;font-weight:700;
      text-align:center;text-decoration:none;color:#fff;cursor:pointer}}
 .save{{background:#5C6BC0}} .share{{background:#FF7043}}
 p{{font-size:.78rem;color:#777;margin-top:16px;text-align:center;line-height:1.6}}
 .home{{color:#3949AB}}
</style></head><body>
<h1>📚 MBTI Book Talk 네컷</h1>
<img src="{img}" alt="MBTI 네컷 사진">
<div class="btns">
  <a class="save" href="{img}" download="MBTI_네컷.jpg">⬇️ 저장하기</a>
  <button class="share" id="sh" style="display:none">📤 공유하기</button>
</div>
<p>아이폰은 사진을 길게 눌러 '사진 앱에 저장'을 누르세요.<br>
이 링크는 만든 뒤 24시간 동안만 열립니다.<br>
<a class="home" href="/">MBTI Book Talk에서 나도 만들기 →</a></p>
<script>
const b=document.getElementById('sh');
if(navigator.share){{b.style.display='block';b.onclick=async()=>{{
  try{{const r=await fetch('{img}');const f=new File([await r.blob()],'MBTI_네컷.jpg',{{type:'image/jpeg'}});
    if(navigator.canShare&&navigator.canShare({{files:[f]}}))await navigator.share({{files:[f],title:'{title}'}});
    else await navigator.share({{url:location.href,title:'{title}'}});}}catch(e){{}}
}};}}
</script>
</body></html>"""
