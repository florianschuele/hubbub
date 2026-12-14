import { describe, expect, it } from "vitest";

import { b64url } from "../src/data/encoding";
import { normalizeGatewayUrl, parsePairingFragment } from "../src/app/pairing-link";

const link = (data: unknown) =>
  "#pair=" + b64url(new TextEncoder().encode(JSON.stringify(data)));

describe("pairing link", () => {
  it("parses a valid link", () => {
    expect(
      parsePairingFragment(link({ v: 1, u: "https://home.example.org", s: "xvpU56XckNAFBcoj8o7n7w" })),
    ).toEqual({ gatewayUrl: "https://home.example.org", secret: "xvpU56XckNAFBcoj8o7n7w" });
  });

  it.each([
    "",
    "#pair=",
    "#pair=!!!",
    link({ v: 2, u: "https://x", s: "xvpU56XckNAFBcoj8o7n7w" }),
    link({ v: 1, u: "http://evil.example", s: "xvpU56XckNAFBcoj8o7n7w" }),
    link({ v: 1, u: "https://x", s: "short" }),
    link({ v: 1, u: "javascript:alert(1)", s: "xvpU56XckNAFBcoj8o7n7w" }),
  ])("rejects %s", (hash) => {
    expect(parsePairingFragment(hash)).toBeNull();
  });

  it.each([
    ["home.example.org", "https://home.example.org"],
    ["https://home.example.org/", "https://home.example.org"],
    ["https://h.ts.net:8443", "https://h.ts.net:8443"],
    ["http://127.0.0.1:8123", "http://127.0.0.1:8123"],
    ["http://home.example.org", null],
    ["https://home.example.org/path", null],
  ])("normalizes %s", (input, expected) => {
    expect(normalizeGatewayUrl(input)).toBe(expected);
  });
});
