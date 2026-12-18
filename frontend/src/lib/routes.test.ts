import { describe, expect, it } from "vitest";

import { resolveRoute } from "./routes";

const TOKEN = "AbCdEf0123456789_-xyz";

describe("resolveRoute", () => {
  it("routes assessment links", () => {
    expect(resolveRoute(`/assessment/${TOKEN}`)).toEqual({ kind: "assessment", token: TOKEN });
    expect(resolveRoute(`/assessment/${TOKEN}/`)).toEqual({ kind: "assessment", token: TOKEN });
  });

  it("routes offer links", () => {
    expect(resolveRoute(`/offer/${TOKEN}`)).toEqual({ kind: "offer", token: TOKEN });
  });

  it("falls back to the HR app for anything else", () => {
    expect(resolveRoute("/")).toEqual({ kind: "app" });
    expect(resolveRoute("/assessment/short")).toEqual({ kind: "app" });
    expect(resolveRoute(`/assessment/${TOKEN}/extra`)).toEqual({ kind: "app" });
    expect(resolveRoute("/offer/<script>alert(1)</script>")).toEqual({ kind: "app" });
  });
});
