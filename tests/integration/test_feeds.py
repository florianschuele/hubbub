"""Calendar feeds: the family calendar in a phone's own calendar app."""

from __future__ import annotations

import json

from custom_components.hubbub.domain import new_ulid
from tests.device_signer import TestDevice

from .helpers import HOST, PUBLIC_URL, Admin, P, adult_id, delete, pair, put, signed


def path_of(url: str) -> str:
    assert url.startswith(f"{PUBLIC_URL}{P}/feed/") and url.endswith(".ics")
    return url.removeprefix(PUBLIC_URL)


async def test_admin_creates_a_feed(hass, enabled: Admin, client, setup_hubbub) -> None:
    household = setup_hubbub.runtime_data.household
    member_id = adult_id(setup_hubbub)
    await enabled.call(
        "hubbub/sync",
        cursor=None,
        ops=[
            put(
                "events",
                new_ulid(),
                summary="Swimming",
                start="2026-12-21T17:00:00",
                end="2026-12-21T18:00:00",
                tz="Europe/Berlin",
                rrule="FREQ=WEEKLY",
            )
        ],
    )
    result = await enabled.call("hubbub/feeds/create", member_id=member_id, scope="mine")
    url = result["url"]
    token = url.rsplit("/", 1)[1].removesuffix(".ics")
    assert result["feeds"] == [result["feed"]]
    assert "token_hash" not in result["feed"]

    resp = await client.get(path_of(url))
    assert resp.status == 200
    assert resp.headers["Content-Type"] == "text/calendar; charset=utf-8"
    assert resp.headers["Cache-Control"] == "no-store"
    body = await resp.text()
    assert "SUMMARY:Swimming" in body and "RRULE:FREQ=WEEKLY" in body
    assert (await enabled.call("hubbub/feeds/list"))["feeds"][0]["last_used"] is not None

    # only a hash of the secret is kept, and it is never logged
    state = setup_hubbub.runtime_data.remote.state
    assert token not in json.dumps(state.to_data())
    wrong = token[:-1] + ("A" if token[-1] != "A" else "B")
    assert (await client.get(f"{P}/feed/{wrong}.ics")).status == 404
    assert token[:20] not in json.dumps(await enabled.call("hubbub/audit"))
    assert any(e["kind"] == "feed_unknown" for e in await enabled.call("hubbub/audit"))

    # everything else is the gateway's usual 404
    for odd in (f"{P}/feed/{token}", f"{P}/feed/{token}.ics?x=1", f"{P}/feed/short.ics"):
        resp = await client.get(odd)
        assert (resp.status, await resp.text()) == (404, "404: Not Found")

    # the kill switch and revoking stop it at once
    await enabled.call("hubbub/gateway/update", enabled=False)
    assert (await client.get(path_of(url))).status == 404
    await enabled.call("hubbub/gateway/update", enabled=True)
    assert (await client.get(path_of(url))).status == 200
    feed_id = result["feed"]["id"]
    assert (await enabled.call("hubbub/feeds/revoke", feed_id=feed_id))["feeds"] == []
    assert (await client.get(path_of(url))).status == 404
    assert household.get("members", member_id) is not None


async def test_feeds_need_remote_access(admin: Admin, setup_hubbub) -> None:
    member_id = adult_id(setup_hubbub)
    error = await admin.error("hubbub/feeds/create", member_id=member_id, scope="mine")
    assert error == "remote_access_off"


async def test_deleting_a_member_ends_their_feeds(enabled: Admin, client, setup_hubbub) -> None:
    child = new_ulid()
    await enabled.call(
        "hubbub/sync", cursor=None, ops=[put("members", child, name="Leo", kind="child")]
    )
    url = (await enabled.call("hubbub/feeds/create", member_id=child, scope="family"))["url"]
    assert (await client.get(path_of(url))).status == 200
    await enabled.call("hubbub/sync", cursor=None, ops=[delete("members", child)])
    assert (await client.get(path_of(url))).status == 404
    assert (await enabled.call("hubbub/feeds/list"))["feeds"] == []


async def test_calendar_apps_are_throttled(enabled: Admin, client, setup_hubbub) -> None:
    url = (
        await enabled.call("hubbub/feeds/create", member_id=adult_id(setup_hubbub), scope="family")
    )["url"]
    statuses = [(await client.get(path_of(url))).status for _ in range(12)]
    assert statuses[:10] == [200] * 10
    assert statuses[-1] == 429


async def test_phones_manage_their_own_feeds(hass, enabled: Admin, client, setup_hubbub) -> None:
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    resp = await signed(client, device, "POST", f"{P}/feeds", {"scope": "family", "name": "Pixel"})
    assert resp.status == 200
    created = await resp.json()
    assert (created["feed"]["scope"], created["feed"]["name"]) == ("family", "Pixel")
    assert (await client.get(path_of(created["url"]))).status == 200

    resp = await signed(client, device, "GET", f"{P}/feeds")
    assert [f["id"] for f in (await resp.json())["feeds"]] == [created["feed"]["id"]]
    resp = await signed(client, device, "POST", f"{P}/feeds", {"scope": "everything"})
    assert (resp.status, await resp.json()) == (400, {"error": "invalid_scope"})

    # someone else's feed is not the phone's to end
    child = new_ulid()
    await enabled.call(
        "hubbub/sync", cursor=None, ops=[put("members", child, name="Leo", kind="child")]
    )
    other = (await enabled.call("hubbub/feeds/create", member_id=child, scope="mine"))["feed"]
    resp = await signed(client, device, "DELETE", f"{P}/feeds", {"id": other["id"]})
    assert (resp.status, await resp.json()) == (400, {"error": "unknown_feed"})

    resp = await signed(client, device, "DELETE", f"{P}/feeds", {"id": created["feed"]["id"]})
    assert resp.status == 204
    assert (await client.get(path_of(created["url"]))).status == 404
    # without a signature there is nothing here
    assert (await client.post(f"{P}/feeds", json={"scope": "mine"})).status == 404
