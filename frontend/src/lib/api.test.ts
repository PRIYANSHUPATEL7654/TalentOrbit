import { describe, expect, it } from "vitest";

import { ApiError, apiRequest, formatLabel, formatPercent } from "./api";
import { mockFetch } from "../test/fetchMock";

describe("apiRequest", () => {
  it("returns parsed JSON and sends a JSON body", async () => {
    const { calls } = mockFetch({ "POST /x": () => ({ body: { ok: true } }) });
    await expect(apiRequest("/x", { method: "POST", body: { a: 1 } })).resolves.toEqual({ ok: true });
    expect(calls[0].body).toEqual({ a: 1 });
  });

  it("turns FastAPI validation errors into readable messages", async () => {
    mockFetch({
      "GET /x": () => ({ status: 422, body: { detail: [{ loc: ["body", "total_positions"], msg: "Value error, must be positive" }] } }),
    });
    const error = await apiRequest("/x").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(422);
    expect((error as ApiError).message).toBe("total positions: must be positive");
  });

  it("formats labels and percentages", () => {
    expect(formatLabel("offer_sent")).toBe("Offer Sent");
    expect(formatLabel(null)).toBe("—");
    expect(formatPercent(null)).toBe("—");
    expect(formatPercent(42.5)).toBe("42.5%");
  });
});
