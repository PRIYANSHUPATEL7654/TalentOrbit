import type { Job } from "./types";

export type JobPayload = {
  title: string;
  description: string;
  required_skills: string[];
  required_qualifications: string[];
  minimum_experience: number;
  location: string | null;
  employment_type: string;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string;
  salary_period: string;
  total_positions: number;
  ats_min_score: number;
  assessment_pass_score: number;
  assessment_question_count: number;
  assessment_duration_minutes: number;
  assessment_max_violations: number;
  offer_validity_days: number;
  offer_terms: Record<string, string> | null;
};

export type FormState = Record<
  | "title" | "description" | "required_skills" | "required_qualifications"
  | "minimum_experience" | "location" | "employment_type" | "salary_min"
  | "salary_max" | "salary_currency" | "salary_period" | "total_positions"
  | "ats_min_score" | "assessment_pass_score" | "assessment_question_count"
  | "assessment_duration_minutes" | "assessment_max_violations"
  | "offer_validity_days" | "offer_terms",
  string
>;

export const DEFAULTS: FormState = {
  title: "",
  description: "",
  required_skills: "",
  required_qualifications: "",
  minimum_experience: "0",
  location: "",
  employment_type: "full-time",
  salary_min: "",
  salary_max: "",
  salary_currency: "INR",
  salary_period: "year",
  total_positions: "1",
  ats_min_score: "70",
  assessment_pass_score: "70",
  assessment_question_count: "45",
  assessment_duration_minutes: "60",
  assessment_max_violations: "3",
  offer_validity_days: "7",
  offer_terms: "",
};

export function fromJob(job: Job): FormState {
  return {
    title: job.title,
    description: job.description,
    required_skills: job.required_skills.join(", "),
    required_qualifications: job.required_qualifications.join("\n"),
    minimum_experience: String(job.minimum_experience),
    location: job.location ?? "",
    employment_type: job.employment_type,
    salary_min: job.salary_min === null ? "" : String(job.salary_min),
    salary_max: job.salary_max === null ? "" : String(job.salary_max),
    salary_currency: job.salary_currency,
    salary_period: job.salary_period,
    total_positions: String(job.total_positions),
    ats_min_score: String(job.ats_min_score),
    assessment_pass_score: String(job.assessment_pass_score),
    assessment_question_count: String(job.assessment_question_count),
    assessment_duration_minutes: String(job.assessment_duration_minutes),
    assessment_max_violations: String(job.assessment_max_violations),
    offer_validity_days: String(job.offer_validity_days),
    offer_terms: Object.entries(job.offer_terms ?? {})
      .map(([key, value]) => `${key}: ${value ?? ""}`)
      .join("\n"),
  };
}

/** Validate the form and build the API payload. Returns an error string or the payload. */
export function buildJobPayload(form: FormState): JobPayload | string {
  const skills = form.required_skills.split(",").map((s) => s.trim()).filter(Boolean);
  if (form.title.trim().length < 2) return "Job title must be at least 2 characters.";
  if (form.description.trim().length < 10) return "Job description must be at least 10 characters.";
  if (skills.length === 0) return "Add at least one required skill.";

  const salaryMin = form.salary_min ? Number(form.salary_min) : null;
  const salaryMax = form.salary_max ? Number(form.salary_max) : null;
  if (salaryMin !== null && salaryMax !== null && salaryMin > salaryMax) {
    return "Minimum salary cannot exceed maximum salary.";
  }

  const terms: Record<string, string> = {};
  for (const line of form.offer_terms.split("\n")) {
    const [key, ...rest] = line.split(":");
    if (key.trim() && rest.length) terms[key.trim()] = rest.join(":").trim();
  }

  return {
    title: form.title.trim(),
    description: form.description.trim(),
    required_skills: skills,
    required_qualifications: form.required_qualifications.split("\n").map((q) => q.trim()).filter(Boolean),
    minimum_experience: Number(form.minimum_experience || 0),
    location: form.location.trim() || null,
    employment_type: form.employment_type,
    salary_min: salaryMin,
    salary_max: salaryMax,
    salary_currency: form.salary_currency,
    salary_period: form.salary_period,
    total_positions: Number(form.total_positions),
    ats_min_score: Number(form.ats_min_score),
    assessment_pass_score: Number(form.assessment_pass_score),
    assessment_question_count: Number(form.assessment_question_count),
    assessment_duration_minutes: Number(form.assessment_duration_minutes),
    assessment_max_violations: Number(form.assessment_max_violations),
    offer_validity_days: Number(form.offer_validity_days),
    offer_terms: Object.keys(terms).length ? terms : null,
  };
}

