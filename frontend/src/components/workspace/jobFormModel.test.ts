import { describe, expect, it } from "vitest";

import { DEFAULTS, buildJobPayload } from "./jobFormModel";

const valid = {
  ...DEFAULTS,
  title: "AI/ML Engineer",
  description: "Build and ship machine learning systems.",
  required_skills: "Python, SQL , , Machine Learning",
  total_positions: "3",
};

describe("buildJobPayload", () => {
  it("builds a clean payload with the default lifecycle rules", () => {
    const payload = buildJobPayload({ ...valid, offer_terms: "Joining date: Within 30 days\nnot a term" });
    expect(typeof payload).toBe("object");
    if (typeof payload === "string") return;
    expect(payload.required_skills).toEqual(["Python", "SQL", "Machine Learning"]);
    expect(payload.total_positions).toBe(3);
    expect(payload.assessment_question_count).toBe(45);
    expect(payload.assessment_duration_minutes).toBe(60);
    expect(payload.assessment_pass_score).toBe(70);
    expect(payload.assessment_max_violations).toBe(3);
    expect(payload.salary_min).toBeNull();
    expect(payload.offer_terms).toEqual({ "Joining date": "Within 30 days" });
  });

  it("rejects missing required fields", () => {
    expect(buildJobPayload({ ...valid, title: " " })).toMatch(/title/i);
    expect(buildJobPayload({ ...valid, description: "short" })).toMatch(/description/i);
    expect(buildJobPayload({ ...valid, required_skills: " , " })).toMatch(/skill/i);
  });

  it("rejects an inverted salary range", () => {
    expect(buildJobPayload({ ...valid, salary_min: "900000", salary_max: "500000" })).toMatch(/salary/i);
  });
});
