# Sync protocol

Every client keeps a full replica of the household and an outbox of pending
*operations*. A sync round trip pushes the outbox and pulls everything that
changed since the client's cursor. The HA panel speaks this over the
WebSocket (`hubbub/sync`); phones speak it over the gateway
(`POST /api/hubbub/v1/sync`).

## Operations

```json
{"id": "<ULID>", "type": "put", "collection": "shopping_items",
 "record_id": "<ULID>", "fields": {"name": "Milk", "list_id": "<ULID>"}}
{"id": "<ULID>", "type": "delete", "collection": "shopping_items", "record_id": "<ULID>"}
```

- Clients generate record and operation IDs (ULIDs) offline.
- `put` creates the record or changes only the listed fields.
- Each result is `applied`, `duplicate` (seen this operation ID before),
  `ignored` (the record was deleted) or `rejected` with an error code.

## Rules

- The server applies operations in arrival order and gives every changed
  record the next sequence number (`seq`).
- Last writer wins per field; deletions win over edits; operation IDs make
  retries idempotent.
- Deleting a shopping list deletes its items.
- Unknown fields, wrong types, references to missing records and writes the
  principal may not make are rejected, never silently dropped.
- Tombstones and remembered operation IDs are kept for 90 days. A client whose
  cursor is older gets `"full": true` and replaces its replica.

## Request and response

```json
// request
{"cursor": 41, "ops": [ ... at most 500 ... ]}
// response
{"results": [{"id": "...", "status": "applied"}],
 "changes": [{"collection": "shopping_items", "record": {"id": "...", "seq": 42, ...}}],
 "full": false, "cursor": 42, "capabilities": ["members", "shopping"]}
```

## Live updates

`hubbub/subscribe` (WebSocket) and `GET /api/hubbub/v1/stream` (newline-
delimited JSON over a streamed response) send `{"cursor": n}` whenever
something changed; the client then runs a round trip. The stream ends after
five minutes and the client reconnects with a fresh signature.

## Gateway authentication

See [security-model.md](security-model.md). Every gateway request is signed:

```
HUBBUB1\n<host>\n<METHOD>\n<path>\n<timestamp ms>\n<nonce>\n<sha256(body) hex>
```

with ECDSA P-256 / SHA-256, signature as raw `r||s` in base64url, in the
headers `X-Hubbub-Device`, `X-Hubbub-Timestamp`, `X-Hubbub-Nonce` and
`X-Hubbub-Signature`. `<host>` is the host of the public address configured
in Home Assistant.
