import { useState } from "react";
import type { User as FirebaseUser } from "firebase/auth";
import { MapPin, Pencil, Plus, Trash2 } from "lucide-react";

import { apiRequest, formatLabel } from "../../lib/api";
import { buttonStyles } from "../styles";
import { Alert, EmptyState, Panel, StatusBadge } from "../ui";
import JobForm from "./JobForm";
import type { JobPayload } from "./jobFormModel";
import type { Job } from "./types";

type Props = {
  jobs: Job[];
  user: FirebaseUser;
  onChanged: (message: string) => Promise<void>;
};

export default function JobsTab({ jobs, user, onChanged }: Props) {
  const [editing, setEditing] = useState<Job | "new" | null>(null);
  const [saving, setSaving] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function save(payload: JobPayload) {
    setSaving(true);
    setError(null);
    try {
      if (editing === "new") {
        await apiRequest("/api/v1/jobs", { method: "POST", body: payload, user });
        setEditing(null);
        await onChanged("Job opening created. New applications will be screened against it automatically.");
      } else if (editing) {
        await apiRequest(`/api/v1/jobs/${editing.id}`, { method: "PATCH", body: payload, user });
        setEditing(null);
        await onChanged("Job opening updated.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the job.");
    } finally {
      setSaving(false);
    }
  }

  async function toggle(job: Job) {
    const action = job.is_active ? "close" : "reopen";
    const warning = job.is_active
      ? `Close "${job.title}"? New applications will no longer be matched to it.`
      : `Reopen "${job.title}"?`;
    if (!window.confirm(warning)) return;
    setBusyId(job.id);
    setError(null);
    try {
      await apiRequest(`/api/v1/jobs/${job.id}`, { method: "PATCH", body: { is_active: !job.is_active }, user });
      await onChanged(`Job ${action === "close" ? "closed" : "reopened"}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : `Could not ${action} the job.`);
    } finally {
      setBusyId(null);
    }
  }

  async function remove(job: Job) {
    if (!window.confirm(`Permanently delete "${job.title}"? This cannot be undone.`)) return;
    setBusyId(job.id);
    setError(null);
    try {
      await apiRequest(`/api/v1/jobs/${job.id}`, { method: "DELETE", user });
      await onChanged("Job deleted.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete the job.");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-6">
      {error && <Alert tone="error">{error}</Alert>}

      {editing && (
        <section className="rounded-2xl border border-blue-200 bg-white p-5 shadow-sm">
          <JobForm
            key={editing === "new" ? "new" : editing.id}
            job={editing === "new" ? null : editing}
            saving={saving}
            onCancel={() => setEditing(null)}
            onSubmit={(payload) => void save(payload)}
          />
        </section>
      )}

      <Panel
        title="Job openings"
        description="Recruitment criteria used for automatic screening, assessment and offers."
        actions={
          !editing && (
            <button type="button" onClick={() => setEditing("new")} className={buttonStyles.primary}>
              <Plus size={16} aria-hidden="true" /> Create job opening
            </button>
          )
        }
      >
        {jobs.length === 0 ? (
          <EmptyState title="No job openings yet" message="Create your first opening. Applications arriving in the recruitment mailbox are matched to active openings automatically." />
        ) : (
          <ul className="space-y-3">
            {jobs.map((job) => (
              <li key={job.id} className="rounded-xl border border-slate-200 p-4">
                <div className="flex flex-col justify-between gap-4 md:flex-row md:items-start">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="font-semibold text-slate-900">{job.title}</h3>
                      <StatusBadge status={job.is_active ? "active" : "closed"} />
                      {job.available_positions === 0 && <StatusBadge status="no_vacancy" label="All positions filled" />}
                    </div>
                    <p className="mt-1 line-clamp-2 text-sm text-slate-600">{job.description}</p>
                    <dl className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-xs text-slate-500">
                      <div><dt className="inline">Positions: </dt><dd className="inline font-semibold text-slate-700">{job.allocated_positions}/{job.total_positions} filled</dd></div>
                      <div><dt className="inline">ATS ≥ </dt><dd className="inline font-semibold text-slate-700">{job.ats_min_score}</dd></div>
                      <div><dt className="inline">Assessment: </dt><dd className="inline font-semibold text-slate-700">{job.assessment_question_count} Q · {job.assessment_duration_minutes} min · pass {job.assessment_pass_score}%</dd></div>
                      <div><dt className="inline">Type: </dt><dd className="inline font-semibold text-slate-700">{formatLabel(job.employment_type)}</dd></div>
                      {job.location && <div className="inline-flex items-center gap-1"><MapPin size={12} aria-hidden="true" />{job.location}</div>}
                    </dl>
                    <div className="mt-3 flex flex-wrap gap-1.5">
                      {job.required_skills.map((skill) => (
                        <span key={skill} className="rounded-md bg-slate-100 px-2 py-0.5 text-xs text-slate-600">{skill}</span>
                      ))}
                    </div>
                  </div>
                  <div className="flex shrink-0 flex-wrap gap-2">
                    <button type="button" onClick={() => setEditing(job)} disabled={busyId === job.id} className={buttonStyles.secondary} aria-label={`Edit ${job.title}`}>
                      <Pencil size={15} aria-hidden="true" /> Edit
                    </button>
                    <button type="button" onClick={() => void toggle(job)} disabled={busyId === job.id} className={buttonStyles.secondary}>
                      {job.is_active ? "Close" : "Reopen"}
                    </button>
                    <button type="button" onClick={() => void remove(job)} disabled={busyId === job.id} className={buttonStyles.danger} aria-label={`Delete ${job.title}`}>
                      <Trash2 size={15} aria-hidden="true" />
                    </button>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}
