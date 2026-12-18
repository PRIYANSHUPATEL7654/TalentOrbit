import { useEffect, useMemo, useState } from "react";
import type { User as FirebaseUser } from "firebase/auth";

import { apiRequest, formatDate } from "../../lib/api";
import { inputStyles } from "../styles";
import { Alert, EmptyState, Panel, Spinner, StatusBadge } from "../ui";
import type { Job, PipelineCandidate } from "./types";

type Props = { jobs: Job[]; user: FirebaseUser; refreshKey: number };

/** Read-only pipeline: candidates progress automatically, HR only monitors. */
export default function CandidatesTab({ jobs, user, refreshKey }: Props) {
  const [jobId, setJobId] = useState("");
  const [status, setStatus] = useState("");
  const [rows, setRows] = useState<PipelineCandidate[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const params = new URLSearchParams();
    if (jobId) params.set("job_id", jobId);
    apiRequest<PipelineCandidate[]>(`/api/v1/candidates?${params}`, { user })
      .then((data) => {
        if (!cancelled) {
          setRows(data);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Could not load candidates.");
      });
    return () => {
      cancelled = true;
    };
  }, [jobId, user, refreshKey]);

  const statuses = useMemo(() => [...new Set((rows ?? []).map((row) => row.status))].sort(), [rows]);
  const visible = (rows ?? []).filter((row) => !status || row.status === status);

  return (
    <Panel title="Candidate pipeline" description="Candidates advance automatically. This view is for monitoring only.">
      <div className="mb-4 flex flex-col gap-3 sm:flex-row">
        <label className="text-sm font-medium text-slate-700 sm:w-64">
          Job
          <select value={jobId} onChange={(e) => setJobId(e.target.value)} className={inputStyles}>
            <option value="">All jobs</option>
            {jobs.map((job) => <option key={job.id} value={job.id}>{job.title}</option>)}
          </select>
        </label>
        <label className="text-sm font-medium text-slate-700 sm:w-64">
          Stage
          <select value={status} onChange={(e) => setStatus(e.target.value)} className={inputStyles}>
            <option value="">All stages</option>
            {statuses.map((value) => <option key={value} value={value}>{value.replaceAll("_", " ")}</option>)}
          </select>
        </label>
      </div>

      {error && <Alert tone="error">{error}</Alert>}
      {!rows && !error && <Spinner label="Loading candidates…" />}
      {rows && visible.length === 0 && (
        <EmptyState title="No candidates yet" message="ATS-qualified applicants appear here after the next Gmail synchronization." />
      )}

      {visible.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-sm">
            <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th scope="col" className="py-2 pr-3">Candidate</th>
                <th scope="col" className="py-2 pr-3">Job</th>
                <th scope="col" className="py-2 pr-3 text-right">ATS</th>
                <th scope="col" className="py-2 pr-3">Stage</th>
                <th scope="col" className="py-2 pr-3 text-right">Assessment</th>
                <th scope="col" className="py-2 pr-3">Offer</th>
                <th scope="col" className="py-2">Updated</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {visible.map((row) => (
                <tr key={row.candidate_id} className="align-top">
                  <td className="py-3 pr-3">
                    <p className="font-medium text-slate-900">{row.full_name}</p>
                    <p className="text-xs text-slate-500">{row.email}</p>
                  </td>
                  <td className="py-3 pr-3 text-slate-700">{row.job_title}</td>
                  <td className="py-3 pr-3 text-right tabular-nums">
                    <span className={row.ats_score >= row.ats_min_score ? "font-semibold text-slate-900" : "text-slate-500"}>{row.ats_score.toFixed(0)}</span>
                  </td>
                  <td className="py-3 pr-3"><StatusBadge status={row.status} /></td>
                  <td className="py-3 pr-3 text-right tabular-nums text-slate-700">
                    {row.assessment_score !== null ? `${row.assessment_score}%` : row.assessment_status ? <StatusBadge status={row.assessment_status} /> : "—"}
                    {row.assessment_violations ? <p className="text-xs text-amber-700">{row.assessment_violations} violation(s)</p> : null}
                  </td>
                  <td className="py-3 pr-3">{row.offer_status ? <StatusBadge status={row.offer_status} /> : "—"}</td>
                  <td className="py-3 text-xs text-slate-500">{formatDate(row.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
