"""index.html 공용 함수가 빠지지 않았는지 (큐레이션을 지우며 _e가 함께 사라져 방 화면이 멈춘 적이 있다)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HTML = (ROOT / "index.html").read_text(encoding="utf-8")
SCRIPTS = HTML + "".join(p.read_text(encoding="utf-8") for p in (ROOT / "js").glob("*.js"))


def _defined(name: str) -> bool:
    return re.search(rf"function\s+{name}\s*\(|(?:const|let)\s+{name}\s*=", SCRIPTS) is not None


def test_shared_helpers_are_defined():
    for name in ("_e", "kEsc", "API_BASE", "fetchCover", "nav", "lsSet"):
        assert _defined(name), name


def test_mbti_test_runs_inside_site_with_same_12_questions():
    assert "mbtibook.netlify.app" not in HTML           # 바깥 검사 페이지로 보내지 않는다
    assert "user-name" not in HTML                      # 이름 입력 화면 없음
    block = HTML[HTML.index("const TQ_QUESTIONS"):HTML.index("const TQ_KID_RESULTS")]
    assert len(re.findall(r'type: "(?:EI|SN|TF|JP)"', block)) == 12
    for age in ("tq-child", "tq-teen", "tq-adult"):
        assert f".{age}" in HTML
