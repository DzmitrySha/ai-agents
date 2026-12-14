"""Installed skills.sh discovery: scan host roots and import by path."""

from __future__ import annotations

from tests.conftest import AUTH

CAVEMAN_MD = """---
name: caveman
description: >
  Ultra-compressed communication mode. Cuts token usage while keeping
  full technical accuracy.
---

# Caveman

Respond terse.
"""


def _prepare(tmp_path, monkeypatch):
    root = tmp_path / "agents" / "skills"
    folder = root / "caveman"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(CAVEMAN_MD, encoding="utf-8")
    (folder / "README.md").write_text("readme\n", encoding="utf-8")
    monkeypatch.setenv("SKILLS_SCAN_ROOTS", str(root))
    monkeypatch.setenv("SKILLS_IMPORT_ROOTS", str(root))
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    from app.settings import get_settings

    get_settings.cache_clear()
    return root, folder


def test_installed_skills_scan_and_import(client, tmp_path, monkeypatch):
    root, folder = _prepare(tmp_path, monkeypatch)

    listed = client.get("/v1/skills/installed", headers=AUTH)
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["roots"] == [str(root)]
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert item["name"] == "caveman"
    assert item["slug"] == "caveman"
    assert item["path"] == str(folder)
    assert item["status"] == "new"
    assert item["source_id"] == f"local:{folder.as_posix().rstrip('/')}/SKILL.md"
    assert item["description"].startswith("Ultra-compressed communication mode")
    assert item["description"] != ">"

    imported = client.post(
        "/v1/skills/import-local", json={"path": item["path"]}, headers=AUTH
    )
    assert imported.status_code == 201, imported.text
    assert imported.json()["created"] == 1

    again = client.get("/v1/skills/installed", headers=AUTH).json()
    assert again["items"][0]["status"] == "installed"


def test_installed_skill_conflict_by_slug(client, tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    created = client.post(
        "/v1/skills",
        json={"name": "Manual caveman", "slug": "caveman", "content": "# x"},
        headers=AUTH,
    )
    assert created.status_code == 201, created.text

    listed = client.get("/v1/skills/installed", headers=AUTH).json()
    assert listed["items"][0]["status"] == "conflict"


def test_installed_skills_missing_root(client, tmp_path, monkeypatch):
    missing = tmp_path / "absent"
    monkeypatch.setenv("SKILLS_SCAN_ROOTS", str(missing))
    from app.settings import get_settings

    get_settings.cache_clear()

    listed = client.get("/v1/skills/installed", headers=AUTH)
    assert listed.status_code == 200, listed.text
    assert listed.json()["items"] == []
    assert listed.json()["roots"] == [str(missing)]
