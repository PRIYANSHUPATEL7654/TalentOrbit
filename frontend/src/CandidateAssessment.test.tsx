import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import CandidateAssessment from "./CandidateAssessment";
import { mockFetch } from "./test/fetchMock";

const TOKEN = "assessment-token-0123456789";
const BASE = `/api/v1/assessments/${TOKEN}`;

const questions = [
  { question: "What does SQL stand for?", options: ["Structured Query Language", "Simple Query List", "Sequential Query Logic", "None"], topic: "SQL", difficulty: "easy" },
  { question: "Which is a Python web framework?", options: ["FastAPI", "Tesseract", "PostgreSQL", "Vite"], topic: "Python", difficulty: "easy" },
];

function assessment(status: "sent" | "started", extra: Record<string, unknown> = {}) {
  return {
    status,
    job_title: "AI/ML Engineer",
    candidate_name: "Asha Rao",
    question_count: questions.length,
    duration_minutes: 60,
    pass_score: 70,
    remaining_seconds: status === "started" ? 3000 : null,
    saved_answers: {},
    integrity_policy: {
      max_violations: 3,
      violation_count: 0,
      remaining_violations: 3,
      monitored_events: ["Switching tabs", "Leaving the window", "Exiting fullscreen"],
      not_collected: ["Camera", "Microphone", "Screenshots", "Keystrokes"],
    },
    questions,
    ...extra,
  };
}

function setVisibility(state: "visible" | "hidden") {
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state });
  document.dispatchEvent(new Event("visibilitychange"));
}

describe("CandidateAssessment", () => {
  it("requires accepting the integrity policy before starting", async () => {
    const { calls } = mockFetch({
      [`GET ${BASE}`]: () => ({ body: assessment("sent") }),
      [`POST ${BASE}/start`]: () => ({ body: { remaining_seconds: 3600 } }),
    });
    render(<CandidateAssessment token={TOKEN} />);

    expect(await screen.findByRole("heading", { name: /assessment integrity policy/i })).toBeInTheDocument();
    expect(screen.getByText(/camera, microphone, screenshots, keystrokes/i)).toBeInTheDocument();
    const start = screen.getByRole("button", { name: /start assessment/i });
    expect(start).toBeDisabled();

    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(start);

    expect(await screen.findByText("What does SQL stand for?")).toBeInTheDocument();
    expect(calls.find((c) => c.path.endsWith("/start"))?.body).toEqual({ accept_policy: true });
  });

  it("restores a started assessment with saved answers after a refresh", async () => {
    mockFetch({ [`GET ${BASE}`]: () => ({ body: assessment("started", { saved_answers: { "0": 1 } }) }) });
    render(<CandidateAssessment token={TOKEN} />);

    expect(await screen.findByText("What does SQL stand for?")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Simple Query List" })).toBeChecked();
  });

  it("reports leaving the tab and shows the server's warning", async () => {
    const { calls } = mockFetch({
      [`GET ${BASE}`]: () => ({ body: assessment("started") }),
      [`POST ${BASE}/integrity-events`]: () => ({
        body: { action: "warning", status: "started", violation_count: 1, max_violations: 3, remaining_violations: 2 },
      }),
    });
    render(<CandidateAssessment token={TOKEN} />);
    await screen.findByText("What does SQL stand for?");

    await act(async () => setVisibility("hidden"));
    expect(await screen.findByRole("alertdialog")).toHaveTextContent(/1 of 3 violations/);
    expect(calls.find((c) => c.path.endsWith("/integrity-events"))?.body).toMatchObject({ event_type: "tab_hidden" });
    setVisibility("visible");
  });

  it("closes the assessment when the server terminates it", async () => {
    mockFetch({
      [`GET ${BASE}`]: () => ({ body: assessment("started") }),
      [`POST ${BASE}/integrity-events`]: () => ({
        body: { action: "terminated", status: "terminated", violation_count: 3, max_violations: 3, remaining_violations: 0 },
      }),
    });
    render(<CandidateAssessment token={TOKEN} />);
    await screen.findByText("What does SQL stand for?");

    await act(async () => fireEvent.blur(window));
    expect(await screen.findByText(/submitted automatically/i)).toBeInTheDocument();
    expect(screen.queryByText("What does SQL stand for?")).not.toBeInTheDocument();
  });

  it("explains an invalid link", async () => {
    mockFetch({ [`GET ${BASE}`]: () => ({ status: 404, body: { detail: "Assessment not found." } }) });
    render(<CandidateAssessment token={TOKEN} />);
    expect(await screen.findByText(/link is invalid/i)).toBeInTheDocument();
  });
});
