"""네컷 QR 공유 보관소 테스트."""

import pytest

from server import share_store as ss

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100 + b"\xff\xd9"


@pytest.fixture(autouse=True)
def tmp_share_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(ss, "SHARE_DIR", tmp_path / "shares")
    ss._uploads.clear()
    yield


def test_save_and_load_roundtrip():
    sid = ss.save(JPEG, "1.1.1.1", now=1000)
    assert ss.load(sid, now=1001) == JPEG


def test_expired_share_is_gone():
    sid = ss.save(JPEG, "1.1.1.1", now=1000)
    assert ss.load(sid, now=1000 + ss.TTL_SEC + 1) is None


def test_rejects_non_jpeg_and_oversize():
    with pytest.raises(ss.ShareError) as e:
        ss.save(b"\x89PNG....", "ip")
    assert e.value.status == 400
    with pytest.raises(ss.ShareError) as e:
        ss.save(b"\xff\xd8\xff" + b"0" * ss.MAX_BYTES + b"\xff\xd9", "ip")
    assert e.value.status == 413


def test_rate_limit_per_ip():
    for _ in range(ss.PER_IP_PER_HOUR):
        ss.save(JPEG, "9.9.9.9", now=5000)
    with pytest.raises(ss.ShareError) as e:
        ss.save(JPEG, "9.9.9.9", now=5000)
    assert e.value.status == 429
    ss.save(JPEG, "8.8.8.8", now=5000)                 # 다른 IP는 괜찮다
    ss.save(JPEG, "9.9.9.9", now=5000 + 3601)          # 한 시간 뒤엔 다시 된다


@pytest.mark.parametrize("bad", ["../etc/passwd", "a/b", "", "short", "x" * 40])
def test_invalid_ids_never_touch_the_filesystem(bad):
    assert ss.load(bad) is None


def test_qr_svg_encodes_url():
    svg = ss.qr_svg("https://example.hf.space/s/abc12345")
    assert svg.startswith(b"<?xml") and b"<svg" in svg
