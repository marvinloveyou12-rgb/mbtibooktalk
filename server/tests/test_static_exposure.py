"""정적 파일 공개 범위 테스트 — 화면 파일만 열리고 저장소 내부 파일은 막혀야 한다."""

import pytest
from fastapi.testclient import TestClient

from server.main import app

client = TestClient(app)


@pytest.mark.parametrize("path", ["/", "/index.html", "/admin.html", "/js/data.js", "/js/chars.js", "/img/chars/INTJ.webp", "/img/chars/ESFP.webp"])
def test_site_files_are_served(path):
    assert client.get(path).status_code == 200


@pytest.mark.parametrize("path", [
    "/.git/config", "/.git/index", "/.env", "/server/.env", "/server/main.py", "/server/nl_qa.db",
    "/data/admin.json", "/data/community.json", "/data/log.jsonl", "/data/search_stats.json",
    "/OPERATIONS.md", "/Dockerfile", "/requirements.txt", "/CLAUDE.md",
    "/js/../server/main.py", "/%2e%2e/server/main.py", "/server/skills/librarian-answer/SKILL.md",
])
def test_repository_internals_are_not_served(path):
    assert client.get(path).status_code == 404
