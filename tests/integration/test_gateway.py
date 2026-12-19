"""The phone gateway through Home Assistant's real HTTP stack."""

from __future__ import annotations

import asyncio
import json
import time

from homeassistant.core import Context
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.hubbub.domain import SYSTEM, new_ulid
from custom_components.hubbub.gateway import views
from custom_components.hubbub.gateway.signature import check_digits
from custom_components.hubbub.gateway.state import CENTRAL_APP_ORIGIN
from tests.device_signer import TestDevice
from tests.integration.helpers import (
    HOST,
    PUBLIC_URL,
    Admin,
    P,
    adult_id,
    pair,
    put,
    signed,
)


async def test_everything_is_404_while_disabled(hass, admin, client) -> None:
    device = TestDevice(HOST)
    device.device_id = new_ulid()
    for method, path in (
        ("POST", "/pair"),
        ("GET", "/pair/status"),
        ("POST", "/sync"),
        ("GET", "/stream"),
        ("DELETE", "/device"),
        ("GET", "/nope"),
    ):
        resp = await signed(client, device, method, P + path)
        assert resp.status == 404
        assert await resp.text() == "404: Not Found"
    unknown = await client.get("/definitely-not-a-route")
    assert unknown.status == 404
    assert await unknown.text() == "404: Not Found"


async def test_enabling_requires_public_url(hass, admin) -> None:
    assert await admin.error("hubbub/gateway/update", enabled=True) == "public_url_required"
    assert await admin.error("hubbub/gateway/update", public_url="http://example.org") == (
        "https_required"
    )
    # the phone app's address is a common mix-up
    assert (
        await admin.error("hubbub/gateway/update", public_url="https://hubbub.schuele-embedded.de")
        == "app_address"
    )


async def test_pair_confirm_and_sync(hass, enabled, client, setup_hubbub) -> None:
    device = TestDevice(HOST)
    secret = await pair(enabled, client, setup_hubbub, device, confirm=False)

    # pending: status works, sync does not
    resp = await signed(client, device, "GET", f"{P}/pair/status")
    assert (await resp.json()) == {"status": "pending"}
    resp = await signed(client, device, "POST", f"{P}/sync", {"cursor": None})
    assert resp.status == 404
    # the window is single-use
    resp = await client.post(f"{P}/pair", json=device.pair_body(secret, name="again"))
    assert resp.status == 404

    await enabled.call("hubbub/device/update", device_id=device.device_id, action="confirm")
    resp = await signed(client, device, "GET", f"{P}/pair/status")
    status = await resp.json()
    assert status["status"] == "active"
    assert status["household_name"] == "The Millers"
    assert resp.headers["Cache-Control"] == "no-store"

    list_id, item_id = new_ulid(), new_ulid()
    resp = await signed(
        client,
        device,
        "POST",
        f"{P}/sync",
        {
            "cursor": None,
            "ops": [
                put("shopping_lists", list_id, name="Groceries"),
                put("shopping_items", item_id, list_id=list_id, name="Milk"),
                put("members", new_ulid(), name="Mallory", kind="adult"),
            ],
        },
    )
    assert resp.status == 200
    result = await resp.json()
    assert [r["status"] for r in result["results"]] == ["applied", "applied", "rejected"]
    assert result["results"][2]["error"] == "forbidden"
    household = setup_hubbub.runtime_data.household
    member_id = adult_id(setup_hubbub)
    assert household.get("shopping_items", item_id)["added_by"] == member_id
    # the device appears as seen
    snapshot = await enabled.call("hubbub/gateway/get")
    assert snapshot["devices"][0]["last_seen"] is not None
    assert hass.states.get("sensor.hubbub_paired_devices").state == "1"


async def test_signature_attacks(hass, enabled, client, setup_hubbub) -> None:
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    path = f"{P}/sync"
    body = json.dumps({"cursor": 0}).encode()

    async def send(headers: dict[str, str], data: bytes = body) -> int:
        resp = await client.post(path, data=data, headers=headers)
        return resp.status

    good = device.sign("POST", path, body)
    assert await send(good) == 200
    assert await send(good) == 404, "replayed nonce"
    old = int(time.time() * 1000) - 6 * 60 * 1000
    assert await send(device.sign("POST", path, body, timestamp=old)) == 404, "stale timestamp"
    assert await send(device.sign("POST", path, body, host="other.example.org")) == 404
    assert await send(device.sign("POST", path, body), data=b'{"cursor":1}') == 404, "tampered"
    assert await send(device.sign("POST", "/api/hubbub/v1/stream", body)) == 404, "other path"
    assert await send(device.sign("POST", path, body, device_id=new_ulid())) == 404
    impostor = TestDevice(HOST)
    assert await send(impostor.sign("POST", path, body, device_id=device.device_id)) == 404
    headers = device.sign("POST", path, body)
    headers["X-Hubbub-Signature"] = headers["X-Hubbub-Signature"][::-1]
    assert await send(headers) == 404
    assert await send({}) == 404
    audit = await enabled.call("hubbub/audit")
    # failures are logged at most once per address and minute
    assert "replay" in {a["kind"] for a in audit}


async def test_device_credentials_do_not_open_home_assistant(
    hass, enabled, client, setup_hubbub
) -> None:
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    for path in ("/api/", "/api/states", "/api/config", "/api/hubbub/v1/../../api/states"):
        resp = await client.get(path, headers=device.sign("GET", path))
        assert resp.status in (401, 404), path


async def test_pairing_with_short_code_and_attempt_limit(hass, enabled, client, setup_hubbub):
    member_id = adult_id(setup_hubbub)
    snapshot = await enabled.call("hubbub/pairing/open", member_id=member_id)
    code = snapshot["pairing"]["code"]
    device = TestDevice(HOST)
    for _ in range(4):
        resp = await client.post(f"{P}/pair", json=device.pair_body("AAAA-AAAA", "code"))
        assert resp.status == 404
    resp = await client.post(f"{P}/pair", json=device.pair_body(code, "code", name="Phone"))
    assert resp.status == 201
    answer = await resp.json()
    assert answer["proof"] == device.server_proof(code, "code", answer["device_id"])
    snapshot = await enabled.call("hubbub/gateway/get")
    assert snapshot["devices"][0]["check"] == check_digits(code, device.public_key)

    # pairing is rate limited per address: the five requests above used it up
    gateway = setup_hubbub.runtime_data.remote.gateway
    await enabled.call("hubbub/pairing/open", member_id=member_id)
    window = gateway.pairing.window
    resp = await client.post(f"{P}/pair", json=TestDevice(HOST).pair_body(window.code, "code"))
    assert resp.status == 404
    assert window.attempts_left == 5  # refused before the code was even compared

    # five wrong codes use up the code, but not the QR code (review F6)
    from custom_components.hubbub.gateway.ratelimit import RateLimiter

    gateway._pair_per_ip = RateLimiter(rate=100, per=1, burst=100)
    for _ in range(5):
        await client.post(f"{P}/pair", json=device.pair_body("AAAA-AAAA", "code"))
    resp = await client.post(f"{P}/pair", json=TestDevice(HOST).pair_body(window.code, "code"))
    assert resp.status == 404  # the right code is too late now
    pairing = (await enabled.call("hubbub/gateway/get"))["pairing"]
    assert pairing["code"] is None
    assert pairing["link"]
    resp = await client.post(f"{P}/pair", json=TestDevice(HOST).pair_body(window.secret))
    assert resp.status == 201


async def test_pairing_proof_is_bound_to_the_key(hass, enabled, client, setup_hubbub) -> None:
    """Whoever sees the pairing request (a tunnel) cannot pair a key of their own with it."""
    await enabled.call("hubbub/pairing/open", member_id=adult_id(setup_hubbub))
    window = setup_hubbub.runtime_data.remote.gateway.pairing.window
    phone, intruder = TestDevice(HOST), TestDevice(HOST)
    for via, credential in (("secret", window.secret), ("code", window.code)):
        seen = phone.pair_body(credential, via)
        assert credential not in json.dumps(seen)
        resp = await client.post(f"{P}/pair", json={**seen, "public_key": intruder.public_key})
        assert resp.status == 404
    resp = await client.post(f"{P}/pair", json=phone.pair_body(window.secret))
    assert resp.status == 201


async def test_pairing_rules(hass, enabled, client, setup_hubbub) -> None:
    assert await enabled.error("hubbub/pairing/open", member_id=new_ulid()) == "unknown_member"
    await enabled.call("hubbub/pairing/open", member_id=adult_id(setup_hubbub))
    secret = setup_hubbub.runtime_data.remote.gateway.pairing.window.secret
    good = TestDevice(HOST).pair_body(secret)
    for bad in (
        {**good, "public_key": "nope"},
        {**good, "name": ""},
        {**good, "via": "pin"},
        {**good, "proof": 5},
        {"secret": secret, "public_key": good["public_key"], "name": "x"},  # the old way
        [1, 2],
    ):
        resp = await client.post(f"{P}/pair", json=bad)
        assert resp.status == 404


async def test_revoke_and_kill_switch(hass, enabled, client, setup_hubbub) -> None:
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    assert (await signed(client, device, "POST", f"{P}/sync", {"cursor": 0})).status == 200

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.hubbub_remote_access"}, blocking=True
    )
    assert (await signed(client, device, "POST", f"{P}/sync", {"cursor": 0})).status == 404
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.hubbub_remote_access"}, blocking=True
    )
    assert (await signed(client, device, "POST", f"{P}/sync", {"cursor": 0})).status == 200

    await enabled.call("hubbub/device/update", device_id=device.device_id, action="revoke")
    assert (await signed(client, device, "POST", f"{P}/sync", {"cursor": 0})).status == 404
    assert hass.states.get("sensor.hubbub_paired_devices").state == "0"
    await enabled.call("hubbub/device/update", device_id=device.device_id, action="remove")
    assert (await enabled.call("hubbub/gateway/get"))["devices"] == []


async def test_only_admins_switch_remote_access_on(
    hass, enabled, client, setup_hubbub, hass_admin_user
) -> None:
    """Every HA user may call entity actions; switching phones back on is an admin's (G3)."""
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    user = await hass.auth.async_create_user("Ben", group_ids=["system-users"])
    switch = {"entity_id": "switch.hubbub_remote_access"}
    await hass.services.async_call("switch", "turn_off", switch, blocking=True)

    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            "switch", "turn_on", switch, blocking=True, context=Context(user_id=user.id)
        )
    assert hass.states.get("switch.hubbub_remote_access").state == "off"
    assert (await signed(client, device, "POST", f"{P}/sync", {"cursor": 0})).status == 404

    await hass.services.async_call(
        "switch", "turn_on", switch, blocking=True, context=Context(user_id=hass_admin_user.id)
    )
    assert (await signed(client, device, "POST", f"{P}/sync", {"cursor": 0})).status == 200
    await hass.services.async_call("switch", "turn_off", switch, blocking=True)
    await hass.services.async_call("switch", "turn_on", switch, blocking=True)  # automations
    assert hass.states.get("switch.hubbub_remote_access").state == "on"


async def test_adults_switch_remote_access_off(hass, enabled, setup_hubbub) -> None:
    """An emergency stop for every adult, not for a child or the wall tablet (G3)."""
    household = setup_hubbub.runtime_data.household
    anna, ben = new_ulid(), new_ulid()
    users = {
        name: await hass.auth.async_create_user(name, group_ids=["system-users"])
        for name in ("Anna", "Ben", "Wall")
    }
    household.apply(
        [
            put("members", anna, name="Anna", kind="adult", ha_user_id=users["Anna"].id),
            put("members", ben, name="Ben", kind="child", ha_user_id=users["Ben"].id),
        ],
        SYSTEM,
    )
    switch = {"entity_id": "switch.hubbub_remote_access"}

    async def call(action: str, user: str) -> None:
        context = Context(user_id=users[user].id)
        await hass.services.async_call("switch", action, switch, blocking=True, context=context)

    for user in ("Ben", "Wall"):
        with pytest.raises(Unauthorized):
            await call("turn_off", user)
    assert hass.states.get("switch.hubbub_remote_access").state == "on"
    await call("turn_off", "Anna")
    assert hass.states.get("switch.hubbub_remote_access").state == "off"
    with pytest.raises(Unauthorized):
        await call("turn_on", "Anna")  # switching on stays the admin's


async def test_device_signs_itself_out(hass, enabled, client, setup_hubbub) -> None:
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    assert (await signed(client, device, "DELETE", f"{P}/device")).status == 204
    assert (await signed(client, device, "POST", f"{P}/sync", {"cursor": 0})).status == 404


async def test_deleting_member_revokes_devices(hass, enabled, client, setup_hubbub) -> None:
    from custom_components.hubbub.domain import SYSTEM

    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    setup_hubbub.runtime_data.household.apply(
        [
            {
                "id": new_ulid(),
                "type": "delete",
                "collection": "members",
                "record_id": adult_id(setup_hubbub),
            }
        ],
        SYSTEM,
    )
    assert (await signed(client, device, "POST", f"{P}/sync", {"cursor": 0})).status == 404


async def test_cors(hass, enabled, client, setup_hubbub) -> None:
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    preflight = {
        "Origin": CENTRAL_APP_ORIGIN,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-hubbub-signature",
    }
    resp = await client.options(f"{P}/sync", headers=preflight)
    assert resp.status == 204
    assert resp.headers["Access-Control-Allow-Origin"] == CENTRAL_APP_ORIGIN
    assert "X-Hubbub-Signature" in resp.headers["Access-Control-Allow-Headers"]
    assert "Access-Control-Allow-Credentials" not in resp.headers

    evil = {**preflight, "Origin": "https://evil.example"}
    assert (await client.options(f"{P}/sync", headers=evil)).status == 404

    body = json.dumps({"cursor": 0}).encode()
    headers = device.sign("POST", f"{P}/sync", body) | {"Origin": CENTRAL_APP_ORIGIN}
    resp = await client.post(f"{P}/sync", data=body, headers=headers)
    assert resp.headers["Access-Control-Allow-Origin"] == CENTRAL_APP_ORIGIN
    headers = device.sign("POST", f"{P}/sync", body) | {"Origin": "https://evil.example"}
    assert (await client.post(f"{P}/sync", data=body, headers=headers)).status == 404
    # the Pi-served app is same-origin
    headers = device.sign("POST", f"{P}/sync", body) | {"Origin": PUBLIC_URL}
    resp = await client.post(f"{P}/sync", data=body, headers=headers)
    assert resp.status == 200
    assert "Access-Control-Allow-Origin" not in resp.headers

    # turning the central app off removes it from the allowlist
    await enabled.call("hubbub/gateway/update", allow_central_app=False)
    assert (await client.options(f"{P}/sync", headers=preflight)).status == 404


async def test_body_limit(hass, enabled, client, setup_hubbub) -> None:
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    big = json.dumps({"cursor": 0, "ops": [], "x": "a" * 300_000}).encode()
    resp = await client.post(f"{P}/sync", data=big, headers=device.sign("POST", f"{P}/sync", big))
    assert resp.status == 404


async def test_bad_payloads_from_a_valid_device(hass, enabled, client, setup_hubbub) -> None:
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    for payload in (
        [],
        {"cursor": "x"},
        {"cursor": 0, "ops": "x"},
        {"cursor": 0, "ops": [{}] * 501},
    ):
        resp = await signed(client, device, "POST", f"{P}/sync", payload)
        assert resp.status == 400, payload
    # a field from a newer app is ignored, so apps and servers can be updated apart
    resp = await signed(client, device, "POST", f"{P}/sync", {"cursor": 0, "later": 1})
    assert resp.status == 200
    assert {"meals", "pinboard", "push"} <= set((await resp.json())["capabilities"])


async def test_lockout_after_repeated_failures(
    hass, enabled, client, setup_hubbub, monkeypatch
) -> None:
    # the test client connects from 127.0.0.1; pretend it is somewhere on the internet
    monkeypatch.setattr(views, "shared_address", lambda remote: False)
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    events = []
    hass.bus.async_listen("hubbub_auth_lockout", events.append)
    for _ in range(20):
        await client.post(f"{P}/sync", data=b"{}", headers={"X-Hubbub-Device": "x"})
    await hass.async_block_till_done()
    assert len(events) == 1
    # the address is locked out for anything without a known device ID ...
    resp = await client.post(f"{P}/pair", json=TestDevice(HOST).pair_body("x"))
    assert resp.status == 404
    # ... but a phone that shares it (carrier NAT, café Wi-Fi) keeps working (review F7)
    assert (await signed(client, device, "POST", f"{P}/sync", {"cursor": 0})).status == 200
    assert "lockout" in {a["kind"] for a in await enabled.call("hubbub/audit")}


async def test_strangers_cannot_use_up_the_phones_budget(
    hass, enabled, client, setup_hubbub
) -> None:
    """Floods without a device ID use the shared limits, not the phones' (review F7)."""
    gateway = setup_hubbub.runtime_data.remote.gateway
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    while gateway._global.allow("all"):
        pass  # someone used up everyone's budget
    while gateway._per_ip.allow("127.0.0.1"):
        pass  # and this address's
    assert (await client.post(f"{P}/sync", data=b"{}", headers={views.H_DEVICE: "x"})).status == 404
    assert (await signed(client, device, "POST", f"{P}/sync", {"cursor": 0})).status == 200
    preflight = await client.options(
        f"{P}/sync",
        headers={"Origin": CENTRAL_APP_ORIGIN, "Access-Control-Request-Method": "POST"},
    )
    assert preflight.status == 204


async def test_no_lockout_of_a_shared_address(hass, enabled, client, setup_hubbub) -> None:
    """Behind a proxy that hides clients, everyone has its address: noise must not lock out."""
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    for _ in range(40):
        await client.post(f"{P}/sync", data=b"{}", headers={"X-Hubbub-Device": "x"})
    assert (await signed(client, device, "POST", f"{P}/sync", {"cursor": 0})).status == 200
    kinds = [a["kind"] for a in await enabled.call("hubbub/audit")]
    assert "lockout" not in kinds and "auth_failed" in kinds


async def test_wrong_methods_look_like_nothing_is_there(hass, enabled, client) -> None:
    for method, path in (
        ("GET", "sync"),
        ("HEAD", "sync"),
        ("PUT", "pair"),
        ("POST", "stream"),
        ("PATCH", "device"),
        ("POST", "nothing"),
    ):
        resp = await client.request(method, f"{P}/{path}")
        assert resp.status == 404, (method, path)
        assert "Allow" not in resp.headers
    resp = await client.request("POST", "/hubbub-app/index.html")
    assert resp.status == 404


async def test_stream_nudges(hass, enabled, client, setup_hubbub) -> None:
    from custom_components.hubbub.domain import SYSTEM

    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    resp = await signed(client, device, "GET", f"{P}/stream")
    assert resp.status == 200
    first = json.loads(await resp.content.readline())
    setup_hubbub.runtime_data.household.apply(
        [put("shopping_lists", new_ulid(), name="Food")], SYSTEM
    )
    second = json.loads(await asyncio.wait_for(resp.content.readline(), 5))
    assert second["cursor"] == first["cursor"] + 1

    # at most two streams per device
    second_stream = await signed(client, device, "GET", f"{P}/stream")
    third = await signed(client, device, "GET", f"{P}/stream")
    assert third.status == 429

    # revoking ends the stream
    await enabled.call("hubbub/device/update", device_id=device.device_id, action="revoke")
    setup_hubbub.runtime_data.household.apply(
        [put("shopping_lists", new_ulid(), name="More")], SYSTEM
    )
    assert await asyncio.wait_for(resp.content.read(), 5) == b""
    second_stream.close()


async def test_selfcheck_detects_exposure(
    hass, setup_hubbub, hass_ws_client, aioclient_mock
) -> None:
    aioclient_mock.get(PUBLIC_URL + "/", status=200)
    aioclient_mock.get(PUBLIC_URL + "/auth/authorize", status=200)
    aioclient_mock.get(PUBLIC_URL + "/api/", status=401)
    admin = Admin(await hass_ws_client(hass))
    snapshot = await admin.call("hubbub/gateway/update", public_url=PUBLIC_URL, enabled=True)
    assert snapshot["selfcheck"]["status"] == "exposed"
    assert len(snapshot["selfcheck"]["findings"]) == 3
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.hubbub_exposure_problem").state == "on"
    assert ir.async_get(hass).async_get_issue("hubbub", "exposure_problem") is not None

    aioclient_mock.clear_requests()
    for path in ("/", "/auth/authorize", "/api/"):
        aioclient_mock.get(PUBLIC_URL + path, status=404)
    snapshot = await admin.call("hubbub/gateway/selfcheck")
    assert snapshot["selfcheck"]["status"] == "ok"
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.hubbub_exposure_problem").state == "off"
    assert ir.async_get(hass).async_get_issue("hubbub", "exposure_problem") is None


async def test_admin_commands_need_admin(
    hass, setup_hubbub, hass_ws_client, hass_read_only_access_token
) -> None:
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    for command in ("hubbub/gateway/get", "hubbub/audit", "hubbub/gateway/subscribe"):
        await ws.send_json_auto_id({"type": command})
        msg = await ws.receive_json()
        assert msg["error"]["code"] == "unauthorized", command


async def test_gateway_survives_reload(hass, enabled, client, setup_hubbub) -> None:
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    assert await hass.config_entries.async_reload(setup_hubbub.entry_id)
    await hass.async_block_till_done()
    assert (await signed(client, device, "POST", f"{P}/sync", {"cursor": 0})).status == 200


async def test_revoked_phone_retrying_does_not_lock_out_household(
    hass, enabled, client, setup_hubbub
) -> None:
    stale, fresh = TestDevice(HOST), TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, stale)
    gateway = setup_hubbub.runtime_data.remote.gateway
    from custom_components.hubbub.gateway.ratelimit import RateLimiter

    gateway._pair_per_ip = RateLimiter(rate=100, per=1, burst=100)
    await enabled.call("hubbub/device/update", device_id=stale.device_id, action="revoke")
    for _ in range(30):  # a forgotten phone keeps retrying from the shared home address
        assert (await signed(client, stale, "POST", f"{P}/sync", {"cursor": 0})).status == 404
    await pair(enabled, client, setup_hubbub, fresh)
    assert (await signed(client, fresh, "POST", f"{P}/sync", {"cursor": 0})).status == 200


async def test_one_pairing_window_admits_one_phone(hass, enabled, client, setup_hubbub) -> None:
    """Two phones with the same link: one still sending while the other pairs."""
    await enabled.call("hubbub/pairing/open", member_id=adult_id(setup_hubbub))
    secret = setup_hubbub.runtime_data.remote.gateway.pairing.window.secret
    slow, fast = TestDevice(HOST), TestDevice(HOST)
    body = json.dumps(slow.pair_body(secret, name="Slow")).encode()
    rest = asyncio.Event()

    async def trickle():
        yield body[:10]
        await rest.wait()
        yield body[10:]

    pending = asyncio.ensure_future(client.post(f"{P}/pair", data=trickle()))
    await asyncio.sleep(0.05)  # the slow phone is past the door, sending its body
    resp = await client.post(f"{P}/pair", json=fast.pair_body(secret, name="Fast"))
    assert resp.status == 201
    rest.set()
    assert (await pending).status == 404
    devices = (await enabled.call("hubbub/gateway/get"))["devices"]
    assert [d["name"] for d in devices] == ["Fast"]


async def test_requests_signed_before_a_restart_are_refused(
    hass, enabled, client, setup_hubbub
) -> None:
    """The nonces seen before a restart are gone, so older requests could be replays."""
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    started = setup_hubbub.runtime_data.remote.gateway._started_ms
    resp = await signed(client, device, "POST", f"{P}/sync", {"cursor": 0}, timestamp=started - 1)
    assert resp.status == 404
    resp = await signed(client, device, "POST", f"{P}/sync", {"cursor": 0})
    assert resp.status == 200


async def test_no_replay_after_a_restart_when_the_phone_clock_runs_fast(
    hass, enabled, client, setup_hubbub
) -> None:
    """Review F9: a request stamped after the restart time was replayable once."""
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    body = json.dumps({"cursor": 0}).encode()
    ahead = int(time.time() * 1000) + 120_000  # the phone's clock runs two minutes fast
    headers = device.sign("POST", f"{P}/sync", body, timestamp=ahead)
    assert (await client.post(f"{P}/sync", data=body, headers=headers)).status == 200
    assert (await client.post(f"{P}/sync", data=body, headers=headers)).status == 404
    assert await hass.config_entries.async_reload(setup_hubbub.entry_id)  # a restart
    await hass.async_block_till_done()
    assert (await client.post(f"{P}/sync", data=body, headers=headers)).status == 404
    newer = device.sign("POST", f"{P}/sync", body, timestamp=ahead + 1000)
    assert (await client.post(f"{P}/sync", data=body, headers=newer)).status == 200
    listed = (await enabled.call("hubbub/gateway/get"))["devices"]
    assert "last_timestamp" not in listed[0]


async def test_odd_requests_are_plain_404s(hass, enabled, client, setup_hubbub, caplog) -> None:
    """Review F15: no tracebacks for NUL bytes or deep JSON; query strings are refused."""
    await enabled.call("hubbub/gateway/update", serve_local_app=True)
    assert (await client.get("/hubbub-app/%00")).status == 404
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    await enabled.call("hubbub/pairing/open", member_id=adult_id(setup_hubbub))
    deep = b"[" * 100_000 + b"]" * 100_000
    assert (await client.post(f"{P}/pair", data=deep)).status == 404
    resp = await client.post(f"{P}/sync", data=deep, headers=device.sign("POST", f"{P}/sync", deep))
    assert resp.status == 400
    headers = device.sign("POST", f"{P}/sync", b"{}")
    assert (await client.post(f"{P}/sync?x=1", data=b"{}", headers=headers)).status == 404
    assert not [r for r in caplog.records if r.levelname in ("ERROR", "CRITICAL")]
