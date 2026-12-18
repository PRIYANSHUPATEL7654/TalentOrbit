import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import OfferResponse from "./OfferResponse";
import { mockFetch } from "./test/fetchMock";

const TOKEN = "offer-token-0123456789";
const BASE = `/api/v1/offers/${TOKEN}`;

const offer = (status: string, extra: Record<string, unknown> = {}) => ({
  status,
  job_title: "AI/ML Engineer",
  candidate_name: "Asha Rao",
  employment_type: "full-time",
  location: "Ahmedabad",
  salary_min: 600000,
  salary_max: 900000,
  salary_currency: "INR",
  salary_period: "year",
  additional_terms: { probation: "6 months" },
  expires_at: "2030-01-01T00:00:00Z",
  responded_at: null,
  position_allocated: false,
  ...extra,
});

describe("OfferResponse", () => {
  it("shows the offer and records acceptance after confirmation", async () => {
    const { calls } = mockFetch({
      [`GET ${BASE}`]: () => ({ body: offer("sent") }),
      [`POST ${BASE}/accept`]: () => ({ body: offer("accepted", { position_allocated: true }) }),
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);

    render(<OfferResponse token={TOKEN} />);
    expect(await screen.findByRole("heading", { name: "AI/ML Engineer" })).toBeInTheDocument();
    expect(screen.getByText(/600,000/)).toBeInTheDocument();
    expect(screen.getByText("6 months")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /accept offer/i }));
    expect(await screen.findByText(/your position has been confirmed/i)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/accept"))).toBe(true);
  });

  it("does nothing when the candidate cancels the confirmation", async () => {
    const { calls } = mockFetch({ [`GET ${BASE}`]: () => ({ body: offer("sent") }) });
    vi.spyOn(window, "confirm").mockReturnValue(false);

    render(<OfferResponse token={TOKEN} />);
    await userEvent.click(await screen.findByRole("button", { name: /decline offer/i }));
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(0);
  });

  it("explains when all positions were filled", async () => {
    mockFetch({
      [`GET ${BASE}`]: () => ({ body: offer("sent") }),
      [`POST ${BASE}/accept`]: () => ({ status: 409, body: { detail: "All positions for this job have been filled." } }),
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);

    render(<OfferResponse token={TOKEN} />);
    await userEvent.click(await screen.findByRole("button", { name: /accept offer/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/all positions/i);
  });

  it("shows a clear message for an invalid link", async () => {
    mockFetch({ [`GET ${BASE}`]: () => ({ status: 404, body: { detail: "Offer not found." } }) });
    render(<OfferResponse token={TOKEN} />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/invalid/i);
  });
});
