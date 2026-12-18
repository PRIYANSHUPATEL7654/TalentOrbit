import { useState } from "react";
import type { FormEvent } from "react";
import { X } from "lucide-react";

import { buttonStyles, inputStyles } from "../styles";
import { DEFAULTS, buildJobPayload, fromJob } from "./jobFormModel";
import type { FormState, JobPayload } from "./jobFormModel";
import type { Job } from "./types";

type Props = {
  job: Job | null;
  saving: boolean;
  onCancel: () => void;
  onSubmit: (payload: JobPayload) => void;
};

export default function JobForm({ job, saving, onCancel, onSubmit }: Props) {
  const [form, setForm] = useState<FormState>(() => (job ? fromJob(job) : DEFAULTS));
  const [error, setError] = useState<string | null>(null);

  function update(key: keyof FormState, value: string) {
    setForm((previous) => ({ ...previous, [key]: value }));
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = buildJobPayload(form);
    if (typeof result === "string") {
      setError(result);
      return;
    }
    setError(null);
    onSubmit(result);
  }

  const field = (key: keyof FormState, label: string, props: Record<string, unknown> = {}) => (
    <label className="text-sm font-medium text-slate-700">
      {label}
      <input value={form[key]} onChange={(e) => update(key, e.target.value)} className={inputStyles} {...props} />
    </label>
  );

  return (
    <form onSubmit={handleSubmit} noValidate aria-label={job ? "Edit job" : "Create job"} className="space-y-6">
      <div className="flex items-center justify-between">
        <h3 className="text-lg font-semibold text-slate-900">{job ? `Edit "${job.title}"` : "New job opening"}</h3>
        <button type="button" onClick={onCancel} aria-label="Close form" className="rounded-lg p-2 text-slate-500 hover:bg-slate-100">
          <X size={18} />
        </button>
      </div>

      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}

      <fieldset className="grid gap-4 sm:grid-cols-2">
        <legend className="mb-2 text-sm font-semibold text-slate-900">Role</legend>
        {field("title", "Job title *", { maxLength: 150, placeholder: "AI/ML Engineer" })}
        {field("required_skills", "Required skills * (comma separated)", { placeholder: "Python, SQL, Machine Learning" })}
        <label className="text-sm font-medium text-slate-700 sm:col-span-2">
          Job description *
          <textarea rows={5} value={form.description} onChange={(e) => update("description", e.target.value)} className={inputStyles} />
        </label>
        <label className="text-sm font-medium text-slate-700 sm:col-span-2">
          Required qualifications (one per line)
          <textarea rows={2} value={form.required_qualifications} onChange={(e) => update("required_qualifications", e.target.value)} className={inputStyles} placeholder="B.Tech in Computer Science or equivalent" />
        </label>
        {field("minimum_experience", "Minimum experience (years)", { type: "number", min: 0, max: 50, step: 0.5 })}
        {field("location", "Location", { placeholder: "Ahmedabad / Remote" })}
        <label className="text-sm font-medium text-slate-700">
          Employment type
          <select value={form.employment_type} onChange={(e) => update("employment_type", e.target.value)} className={inputStyles}>
            <option value="full-time">Full-time</option>
            <option value="part-time">Part-time</option>
            <option value="contract">Contract</option>
            <option value="internship">Internship</option>
            <option value="temporary">Temporary</option>
          </select>
        </label>
        {field("total_positions", "Total positions *", { type: "number", min: 1, max: 1000 })}
      </fieldset>

      <fieldset className="grid gap-4 sm:grid-cols-4">
        <legend className="mb-2 text-sm font-semibold text-slate-900">Compensation</legend>
        {field("salary_min", "Minimum salary", { type: "number", min: 0 })}
        {field("salary_max", "Maximum salary", { type: "number", min: 0 })}
        <label className="text-sm font-medium text-slate-700">
          Currency
          <select value={form.salary_currency} onChange={(e) => update("salary_currency", e.target.value)} className={inputStyles}>
            {["INR", "USD", "EUR", "GBP"].map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </label>
        <label className="text-sm font-medium text-slate-700">
          Period
          <select value={form.salary_period} onChange={(e) => update("salary_period", e.target.value)} className={inputStyles}>
            <option value="year">Per year</option>
            <option value="month">Per month</option>
            <option value="hour">Per hour</option>
          </select>
        </label>
      </fieldset>

      <fieldset className="grid gap-4 sm:grid-cols-3">
        <legend className="mb-2 text-sm font-semibold text-slate-900">Automated evaluation</legend>
        {field("ats_min_score", "ATS minimum score", { type: "number", min: 0, max: 100 })}
        {field("assessment_pass_score", "Assessment pass score (%)", { type: "number", min: 0, max: 100 })}
        {field("assessment_question_count", "Assessment questions", { type: "number", min: 1, max: 100 })}
        {field("assessment_duration_minutes", "Duration (minutes)", { type: "number", min: 5, max: 300 })}
        {field("assessment_max_violations", "Integrity violations allowed", { type: "number", min: 1, max: 10 })}
        {field("offer_validity_days", "Offer validity (days)", { type: "number", min: 1, max: 90 })}
        <label className="text-sm font-medium text-slate-700 sm:col-span-3">
          Additional offer terms (one "Name: value" per line)
          <textarea rows={2} value={form.offer_terms} onChange={(e) => update("offer_terms", e.target.value)} className={inputStyles} placeholder={"Joining date: Within 30 days\nProbation: 6 months"} />
        </label>
      </fieldset>

      <div className="flex flex-wrap justify-end gap-3">
        <button type="button" onClick={onCancel} className={buttonStyles.secondary}>Cancel</button>
        <button type="submit" disabled={saving} className={buttonStyles.primary}>
          {saving ? "Saving…" : job ? "Save changes" : "Create opening"}
        </button>
      </div>
    </form>
  );
}
