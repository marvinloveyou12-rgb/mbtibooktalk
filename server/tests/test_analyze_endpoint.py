"""/api/analyze: 제목 검색 + 전체 검색을 합쳐 관련 도서를 위로, KDC는 결과로 판단."""

import server.main as m
from fastapi.testclient import TestClient


def _xml(items, total):
    body = "".join(
        f"<item><id>{i}</id><title_info>{t}</title_info><author_info>a</author_info>"
        f"<kdc_code_1s>{k}</kdc_code_1s><kdc_name_1s>n</kdc_name_1s></item>" for i, t, k in items)
    return f"<root><total>{total}</total><result>{body}</result></root>"


class _Resp:
    def __init__(self, text): self.text = text


class _Client:
    calls = []
    def __init__(self, *a, **k): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def get(self, url, params=None):
        _Client.calls.append(params)
        if params.get("srchTarget") == "title":
            return _Resp(_xml([("1", "식물의 사생활", "480"), ("2", "반려식물 백과", "525")], 2))
        return _Resp(_xml([("9", "멸종 생물", "490"), ("1", "식물의 사생활", "480"),
                           ("3", "숲속 식물 관찰기", "480")], 120))


def test_analyze_ranks_title_matches_and_votes_kdc(monkeypatch):
    monkeypatch.setattr(m, "API_KEY", "k")
    monkeypatch.setattr(m.httpx, "AsyncClient", _Client)
    r = TestClient(m.app).get("/api/analyze", params={"keyword": "식물"})
    assert r.status_code == 200
    d = r.json()
    titles = [b["title"] for b in d["search_results"]]
    assert titles[-1] == "멸종 생물"
    assert len(titles) == len(set(titles)) == 4
    assert d["kdc"]["code"] == "4" and d["kdc"]["name"] == "자연과학"
    assert d["pagination"]["total"] == 120
    assert {c.get("srchTarget") for c in _Client.calls} == {"title", "total"}
