"""Stable server-side sorting for catalog lists."""

from __future__ import annotations

from tests.conftest import AUTH


def test_agent_tool_skill_sorting(client):
    for slug, name in (("zeta", "Zeta"), ("alpha", "Alpha")):
        assert (
            client.post(
                "/v1/agents",
                headers=AUTH,
                json={"slug": slug, "name": name, "system_prompt": "p"},
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/v1/tools",
                headers=AUTH,
                json={
                    "slug": slug,
                    "name": name,
                    "method": "GET",
                    "url": "https://example.com/x",
                },
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/v1/skills",
                headers=AUTH,
                json={"name": name, "slug": slug, "content": f"# {name}\n"},
            ).status_code
            == 201
        )

    def names(path: str) -> list[str]:
        response = client.get(f"{path}&sort=name&order=asc", headers=AUTH)
        assert response.status_code == 200, response.text
        return [item["name"] for item in response.json()["items"]]

    assert names("/v1/agents?scope=all")[:2] == ["Alpha", "Zeta"]
    assert names("/v1/tools/custom?scope=mine")[:2] == ["Alpha", "Zeta"]
    assert names("/v1/skills?scope=mine")[:2] == ["Alpha", "Zeta"]

    desc = client.get(
        "/v1/agents?scope=all&sort=name&order=desc", headers=AUTH
    ).json()["items"]
    assert [item["name"] for item in desc[:2]] == ["Zeta", "Alpha"]


def test_status_filter_for_agents_tools_skills(client):
    for slug in ("draft-one", "pub-one"):
        assert (
            client.post(
                "/v1/agents",
                headers=AUTH,
                json={"slug": slug, "name": slug, "system_prompt": "p"},
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/v1/tools",
                headers=AUTH,
                json={
                    "slug": slug,
                    "name": slug,
                    "method": "GET",
                    "url": "https://example.com/x",
                },
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/v1/skills",
                headers=AUTH,
                json={"name": slug, "slug": slug, "content": f"# {slug}\n"},
            ).status_code
            == 201
        )

    for slug in ("pub-one",):
        assert (
            client.post(
                f"/v1/agents/{slug}/publish",
                headers=AUTH,
                json={"visibility": "shared"},
            ).status_code
            == 200
        )
        assert client.post(f"/v1/tools/{slug}/publish", headers=AUTH).status_code == 200
        assert client.post(f"/v1/skills/{slug}/publish", headers=AUTH).status_code == 200

    def slugs(path: str) -> list[str]:
        response = client.get(path, headers=AUTH)
        assert response.status_code == 200, response.text
        return sorted(item["slug"] for item in response.json()["items"])

    assert slugs("/v1/agents?scope=all&status=draft") == ["draft-one"]
    assert slugs("/v1/agents?scope=all&status=published") == ["pub-one"]
    assert slugs("/v1/tools/custom?scope=mine&status=draft") == ["draft-one"]
    assert slugs("/v1/tools/custom?scope=mine&status=published") == ["pub-one"]
    assert slugs("/v1/skills?scope=mine&status=draft") == ["draft-one"]
    assert slugs("/v1/skills?scope=mine&status=published") == ["pub-one"]
