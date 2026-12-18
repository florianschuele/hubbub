"""Helpers for gateway tests: a stand-in for the HA panel and for signed phone requests."""

from __future__ import annotations

import json
from typing import Any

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


def delete(collection: str, record_id: str) -> dict[str, Any]:
    return {"id": new_ulid(), "type": "delete", "collection": collection, "record_id": record_id}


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


def adult_id(entry) -> str:
    return entry.runtime_data.household.records("members")[0]["id"]


async def pair(
    admin: Admin,
    client,
    entry,
    device: TestDevice,
    *,
    confirm: bool = True,
    member_id: str | None = None,
) -> str:
    """Pair a phone for a member (the first adult if none is named)."""
    snapshot = await admin.call("hubbub/pairing/open", member_id=member_id or adult_id(entry))
    secret = entry.runtime_data.remote.gateway.pairing.window.secret
    assert snapshot["pairing"]["link"].startswith(CENTRAL_APP_ORIGIN + "/#pair=")
    resp = await client.post(f"{P}/pair", json=device.pair_body(secret))
    assert resp.status == 201, await resp.text()
    answer = await resp.json()
    device.device_id = answer["device_id"]
    assert answer["proof"] == device.server_proof(secret, "secret", answer["device_id"])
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
