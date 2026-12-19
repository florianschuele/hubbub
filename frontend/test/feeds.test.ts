import { describe, expect, it } from "vitest";

import { webcalUrl } from "../src/data/feeds";

describe("feed links", () => {
  it("open calendar apps for http(s) addresses", () => {
    expect(webcalUrl("https://home.example.ts.net/api/hubbub/v1/feed/abc.ics")).toBe(
      "webcal://home.example.ts.net/api/hubbub/v1/feed/abc.ics",
    );
    expect(webcalUrl("http://localhost:8123/api/hubbub/v1/feed/abc.ics")).toBe(
      "webcal://localhost:8123/api/hubbub/v1/feed/abc.ics",
    );
  });

  // the address comes from a server answer (security review 2, G8)
  it.each(["javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,x", "https:x", "", "//x.example"])(
    "never link %s",
    (url) => expect(webcalUrl(url)).toBeNull(),
  );
});
