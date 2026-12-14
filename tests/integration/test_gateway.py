"""The phone gateway through Home Assistant's real HTTP stack."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.hubbub.domain import new_ulid
from custom_components.hubbub.gateway.signature import check_digits
from custom_components.hubbub.gateway.state import CENTRAL_APP_ORIGIN
from tests.device_signer import TestDevice

HOST = "home.example.org"
PUBLIC_URL = f"https://{HOST}"
P = "/api/hubbub/v1"


def put(collection: str, record_id: str, **fields: Any) -> dict[str, Any]:
    return {
        "id": new_ulid(),
        "type": "put",
        "collection": collection,
        "record_id": record_id,
        "fields": fields,
    }


class Admin:
    """The HA panel, over the WebSocket."""

    def __init__(self, ws: Any) -> None:
        self.ws = ws

    async def call(self, type_: str, **data: Any) -> Any:
        await self.ws.send_json_auto_id({"type": type_, **data})
        msg = await self.ws.receive_json()
        if not msg["success"]:
            raise AssertionError(msg["error"])
        return msg["result"]

    async def error(self, type_: str, **data: Any) -> str:
        await self.ws.send_json_auto_id({"type": type_, **data})
        msg = await self.ws.receive_json()
        assert not msg["success"]
        return msg["error"]["message"]


@pytest.fixture
async def admin(hass: HomeAssistant, setup_hubbub, hass_ws_client, aioclient_mock) -> Admin:
    for path in ("/", "/auth/authorize", "/api/"):
        aioclient_mock.get(PUBLIC_URL + path, status=404)
    return Admin(await hass_ws_client(hass))


@pytest.fixture
async def client(hass: HomeAssistant, hass_client_no_auth):
    return await hass_client_no_auth()


@pytest.fixture
async def enabled(admin: Admin) -> Admin:
    await admin.call("hubbub/gateway/update", public_url=PUBLIC_URL, enabled=True)
    return admin


def adult_id(entry) -> str:
    return entry.runtime_data.household.records("members")[0]["id"]


async def pair(admin: Admin, client, entry, device: TestDevice, *, confirm: bool = True) -> str:
    snapshot = await admin.call("hubbub/pairing/open", member_id=adult_id(entry))
    secret = entry.runtime_data.remote.gateway.pairing.window.secret
    assert snapshot["pairing"]["link"].startswith(CENTRAL_APP_ORIGIN + "/#pair=")
    resp = await client.post(
        f"{P}/pair",
        json={"secret": secret, "public_key": device.public_key, "name": "Anna's phone"},
    )
    assert resp.status == 201, await resp.text()
    device.device_id = (await resp.json())["device_id"]
    snapshot = await admin.call("hubbub/gateway/get")
    [listed] = [d for d in snapshot["devices"] if d["id"] == device.device_id]
    assert listed["status"] == "pending"
    assert listed["check"] == check_digits(secret, device.public_key)
    assert snapshot["pairing"] is None  # the window closes after one registration
    if confirm:
        await admin.call("hubbub/device/update", device_id=device.device_id, action="confirm")
    return secret


async def signed(
    client, device: TestDevice, method: str, path: str, payload: Any = None, **sign: Any
):
    body = b"" if payload is None else json.dumps(payload).encode()
    headers = device.sign(method, path, body, **sign)
    if payload is not None:
        headers["Content-Type"] = "application/json"
    return await client.request(method, path, data=body, headers=headers)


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


async def test_pair_confirm_and_sync(hass, enabled, client, setup_hubbub) -> None:
    device = TestDevice(HOST)
    secret = await pair(enabled, client, setup_hubbub, device, confirm=False)

    # pending: status works, sync does not
    resp = await signed(client, device, "GET", f"{P}/pair/status")
    assert (await resp.json()) == {"status": "pending"}
    resp = await signed(client, device, "POST", f"{P}/sync", {"cursor": None})
    assert resp.status == 404
    # the secret is single-use
    resp = await client.post(
        f"{P}/pair", json={"secret": secret, "public_key": device.public_key, "name": "again"}
    )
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
        resp = await client.post(
            f"{P}/pair", json={"code": "AAAA-AAAA", "public_key": device.public_key, "name": "x"}
        )
        assert resp.status == 404
    resp = await client.post(
        f"{P}/pair", json={"code": code.lower(), "public_key": device.public_key, "name": "Phone"}
    )
    assert resp.status == 201
    device_id = (await resp.json())["device_id"]
    snapshot = await enabled.call("hubbub/gateway/get")
    assert snapshot["devices"][0]["check"] == check_digits(code, device.public_key)

    # pairing is rate limited per address: the five requests above used it up
    gateway = setup_hubbub.runtime_data.remote.gateway
    await enabled.call("hubbub/pairing/open", member_id=member_id)
    window = gateway.pairing.window
    resp = await client.post(
        f"{P}/pair",
        json={"code": window.code, "public_key": TestDevice(HOST).public_key, "name": "x"},
    )
    assert resp.status == 404
    assert window.attempts_left == 5  # refused before the code was even compared

    # five wrong codes close the window
    from custom_components.hubbub.gateway.ratelimit import RateLimiter

    gateway._pair_per_ip = RateLimiter(rate=100, per=1, burst=100)
    for _ in range(5):
        await client.post(
            f"{P}/pair", json={"code": "AAAA-AAAA", "public_key": device.public_key, "name": "x"}
        )
    assert (await enabled.call("hubbub/gateway/get"))["pairing"] is None
    assert device_id


async def test_pairing_rules(hass, enabled, client, setup_hubbub) -> None:
    household = setup_hubbub.runtime_data.household
    child = new_ulid()
    household.apply(
        [put("members", child, name="Ben", kind="child")],
        __import__("custom_components.hubbub.domain", fromlist=["SYSTEM"]).SYSTEM,
    )
    assert await enabled.error("hubbub/pairing/open", member_id=child) == "not_an_adult_member"
    await enabled.call("hubbub/pairing/open", member_id=adult_id(setup_hubbub))
    secret = setup_hubbub.runtime_data.remote.gateway.pairing.window.secret
    for bad in (
        {"secret": secret, "public_key": "nope", "name": "x"},
        {"secret": secret, "public_key": TestDevice(HOST).public_key, "name": ""},
        [1, 2],
        {"secret": 5},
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
        {"cursor": 0, "evil": 1},
        {"cursor": 0, "ops": [{}] * 501},
    ):
        resp = await signed(client, device, "POST", f"{P}/sync", payload)
        assert resp.status == 400, payload


async def test_lockout_after_repeated_failures(hass, enabled, client, setup_hubbub) -> None:
    device = TestDevice(HOST)
    await pair(enabled, client, setup_hubbub, device)
    events = []
    hass.bus.async_listen("hubbub_auth_lockout", events.append)
    for _ in range(20):
        await client.post(f"{P}/sync", data=b"{}", headers={"X-Hubbub-Device": "x"})
    await hass.async_block_till_done()
    assert len(events) == 1
    # even a valid request from the locked-out address is refused now
    assert (await signed(client, device, "POST", f"{P}/sync", {"cursor": 0})).status == 404
    assert "lockout" in {a["kind"] for a in await enabled.call("hubbub/audit")}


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
