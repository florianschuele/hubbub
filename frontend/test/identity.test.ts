import { describe, expect, it } from "vitest";

import { fromB64url, hex } from "../src/data/encoding";
import {
  checkDigits,
  createKeyPair,
  pairingKey,
  phoneProof,
  serverProof,
  signRequest,
} from "../src/data/identity";

// Computed by the Python gateway (custom_components/hubbub/gateway/signature.py).
const VECTOR_KEY =
  "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEd1mOX1CWyxw6FHbt5V3kWOW7kuYvsXOi5RWxjQyaMfsVFPu4mIcrdV2Y" +
  "NLzIcyjxiHN0x3GM8GAGjttCy3KL6g";

describe("identity", () => {
  it("computes the same check digits as the server", async () => {
    expect(await checkDigits("ABCD-EFGH", VECTOR_KEY)).toBe("0790");
    expect(await checkDigits("c2VjcmV0", VECTOR_KEY)).toBe("4737");
  });

  it("proves the pairing credential like the server", async () => {
    const device = "01J0000000000000000000000A";
    const secret = await pairingKey("c2VjcmV0", "secret", VECTOR_KEY);
    expect(await phoneProof(secret, VECTOR_KEY)).toBe("wTNN3FcMyIurNB6rN2GcwzeKqkouIuMKFV_8w0v6J04");
    expect(await serverProof(secret, device, VECTOR_KEY)).toBe(
      "tQw45N2G9pZJjThjipmDOWoj85hh2IPy-2RmcwMQsrw",
    );
    const code = await pairingKey("ABCD-EFGH", "code", VECTOR_KEY);
    expect(await phoneProof(code, VECTOR_KEY)).toBe("-rCYQ5qxB7xbk11YeRV_bSYyp8GjN6kUMbmcE3t4G7U");
    expect(await serverProof(code, device, VECTOR_KEY)).toBe(
      "yjJfPLCfG5BY93U6mDevbY-9Qae1CXy_nLgU5RJsYa4",
    );
  });

  it("creates a non-extractable key", async () => {
    const { privateKey, publicKey } = await createKeyPair();
    expect(privateKey.extractable).toBe(false);
    await expect(crypto.subtle.exportKey("pkcs8", privateKey)).rejects.toThrow();
    expect(fromB64url(publicKey).length).toBe(91);
  });

  it("signs the canonical request", async () => {
    const { privateKey, publicKey } = await createKeyPair();
    const body = new TextEncoder().encode('{"cursor":0}');
    const headers = await signRequest(
      { gatewayUrl: "https://home.example.org", deviceId: "01J0000000000000000000000A", privateKey },
      "post",
      "/api/hubbub/v1/sync",
      body,
      1_700_000_000_000,
    );
    const message = [
      "HUBBUB1",
      "home.example.org",
      "POST",
      "/api/hubbub/v1/sync",
      "1700000000000",
      headers["X-Hubbub-Nonce"],
      hex(await crypto.subtle.digest("SHA-256", body)),
    ].join("\n");
    const verifyKey = await crypto.subtle.importKey(
      "spki",
      fromB64url(publicKey),
      { name: "ECDSA", namedCurve: "P-256" },
      false,
      ["verify"],
    );
    const ok = await crypto.subtle.verify(
      { name: "ECDSA", hash: "SHA-256" },
      verifyKey,
      fromB64url(headers["X-Hubbub-Signature"]),
      new TextEncoder().encode(message),
    );
    expect(ok).toBe(true);
    expect(fromB64url(headers["X-Hubbub-Signature"]).length).toBe(64);
  });
});
