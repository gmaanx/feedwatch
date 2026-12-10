from uuid import UUID

import feedparser
import pytest

from app.db.session import get_session_factory
from app.pipeline.ingest import run_source_collection
from app.rss.generator import sanitize_xml_text, validate_rss_xml
from tests.conftest import make_api_source_payload


def test_xml_sanitization_strips_illegal_control_chars():
    cleaned = sanitize_xml_text("Hello\x00\x07 <World> & \"Friends\"")
    assert "\x00" not in cleaned
    assert "\x07" not in cleaned
    assert "<World>" in cleaned


@pytest.mark.asyncio
async def test_rss_validity_feedparser_guids_filtering_caching_and_private_tokens(
    api_client, auth_headers, fixture_server
):
    # Create and populate source
    src_resp = await api_client.post(
        "/api/sources",
        headers=auth_headers,
        json=make_api_source_payload(fixture_server.base_url),
    )
    assert src_resp.status_code == 201
    source_id = UUID(src_resp.json()["id"])

    # Inject XML special chars & control chars in a title to test safe XML escaping
    fixture_server.state.items[0]["title"] = "PostgreSQL 16.8 <Security> & \"Fixes\"\x07"

    factory = get_session_factory()
    async with factory() as session:
        await run_source_collection(session, source_id)

    # 1. All-records public feed
    feed_all_resp = await api_client.post(
        "/api/rss-feeds",
        headers=auth_headers,
        json={
            "name": "All Notices",
            "slug": "all-notices",
            "title": "FeedWatch All Notices",
            "description": "All collected notices",
            "item_limit": 50,
            "update_policy": "keep_original",
        },
    )
    assert feed_all_resp.status_code == 201

    rss1 = await api_client.get("/rss/all-notices.xml")
    assert rss1.status_code == 200
    assert "application/rss+xml" in rss1.headers["content-type"]
    assert "utf-8" in rss1.headers["content-type"].lower()
    etag1 = rss1.headers["etag"]
    last_mod1 = rss1.headers["last-modified"]

    # Validate XML structure + feedparser real RSS reader compatibility
    validation = validate_rss_xml(rss1.content)
    assert validation["valid"] is True, validation["errors"]
    assert validation["item_count"] == 5

    parsed = feedparser.parse(rss1.content)
    assert parsed.bozo == 0
    assert parsed.feed.title == "FeedWatch All Notices"
    assert len(parsed.entries) == 5
    guids_first = {e.id for e in parsed.entries}
    assert len(guids_first) == 5

    # 2. Conditional GET with ETag -> 304 Not Modified
    rss_304_etag = await api_client.get("/rss/all-notices.xml", headers={"If-None-Match": etag1})
    assert rss_304_etag.status_code == 304

    # 3. Conditional GET with Last-Modified -> 304 Not Modified
    rss_304_ims = await api_client.get(
        "/rss/all-notices.xml", headers={"If-Modified-Since": last_mod1}
    )
    assert rss_304_ims.status_code == 304

    # 4. Re-collect unchanged data -> GUIDs remain identical, ETag unchanged
    async with factory() as session:
        await run_source_collection(session, source_id)
    rss_unchanged = await api_client.get("/rss/all-notices.xml")
    parsed_unchanged = feedparser.parse(rss_unchanged.content)
    assert {e.id for e in parsed_unchanged.entries} == guids_first

    # 5. Update one record -> cache invalidated after commit, ETag changes!
    fixture_server.state.items[1]["title"] = "EU Data Act Interoperability Guidance (Rev 2)"
    async with factory() as session:
        await run_source_collection(session, source_id)

    rss_after_update = await api_client.get(
        "/rss/all-notices.xml", headers={"If-None-Match": etag1}
    )
    assert rss_after_update.status_code == 200
    assert rss_after_update.headers["etag"] != etag1
    parsed_after = feedparser.parse(rss_after_update.content)
    # keep_original keeps the exact same GUIDs even after update
    assert {e.id for e in parsed_after.entries} == guids_first

    # 6. Category & custom filtered feed with new_entry_on_update policy
    cats_resp = await api_client.get("/api/categories", headers=auth_headers)
    security_cat = next(c for c in cats_resp.json() if c["slug"] == "security")

    filtered_resp = await api_client.post(
        "/api/rss-feeds",
        headers=auth_headers,
        json={
            "name": "Critical Security Feed",
            "slug": "critical-security",
            "title": "Critical Security Alerts",
            "category_id": security_cat["id"],
            "filter_rules": {
                "include": [{"field": "severity", "operator": "equals", "value": "Critical"}]
            },
            "update_policy": "new_entry_on_update",
        },
    )
    assert filtered_resp.status_code == 201
    sec_xml = await api_client.get("/rss/critical-security.xml")
    parsed_sec = feedparser.parse(sec_xml.content)
    assert len(parsed_sec.entries) == 1
    assert "TLS 1.3" in parsed_sec.entries[0].title

    # 7. Private feed with revocable token
    priv_resp = await api_client.post(
        "/api/rss-feeds",
        headers=auth_headers,
        json={
            "name": "Private Ops Feed",
            "slug": "private-ops",
            "title": "Private Ops Feed",
            "is_private": True,
        },
    )
    assert priv_resp.status_code == 201
    priv_data = priv_resp.json()
    feed_id = priv_data["id"]
    token1 = priv_data["plaintext_token"]
    assert token1 and token1.startswith("fwf_")

    # Missing or wrong token -> 401
    assert (await api_client.get("/rss/private-ops.xml")).status_code == 401
    assert (await api_client.get("/rss/private-ops.xml?token=invalid")).status_code == 401

    # Valid query token or Bearer header -> 200
    assert (await api_client.get(f"/rss/private-ops.xml?token={token1}")).status_code == 200
    assert (
        await api_client.get(
            "/rss/private-ops.xml", headers={"Authorization": f"Bearer {token1}"}
        )
    ).status_code == 200

    # Revoke token -> 401
    rev = await api_client.post(f"/api/rss-feeds/{feed_id}/revoke-token", headers=auth_headers)
    assert rev.status_code == 200
    assert (await api_client.get(f"/rss/private-ops.xml?token={token1}")).status_code == 401

    # Rotate token -> new token works, old stays rejected
    rot = await api_client.post(f"/api/rss-feeds/{feed_id}/rotate-token", headers=auth_headers)
    assert rot.status_code == 200
    token2 = rot.json()["plaintext_token"]
    assert token2 != token1
    assert (await api_client.get(f"/rss/private-ops.xml?token={token2}")).status_code == 200
