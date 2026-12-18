import { useEffect, useState } from "react";
import type { User as FirebaseUser } from "firebase/auth";
import { Download } from "lucide-react";

import { apiRequest, downloadFile } from "../../lib/api";
import { buttonStyles } from "../styles";
import { Alert, EmptyState, Panel, Spinner, StatusBadge } from "../ui";
import type { JobStatistics } from "./types";

const DOWNLOADS = [
  { report: "jobs", label: "Job-wise statistics", description: "Positions, ATS, assessments and offers per job." },
  { report: "pipeline", label: "Candidate pipeline", description: "ATS scores, assessment results, offer status and allocation." },
  { report: "offers", label: "Offers", description: "Offer delivery, responses and position allocation." },
] as const;

export default function ReportsTab({ user, refreshKey }: { user: FirebaseUser; refreshKey: number }) {
  const [stats, setStats] = useState<JobStatistics[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    apiRequest<JobStatistics[]>("/api/v1/reports/jobs", { user })
      .then((data) => !cancelled && setStats(data))
      .catch((err) => !cancelled && setError(err instanceof Error ? err.message : "Could not load reports."));
    return () => {
      cancelled = true;
    };
  }, [user, refreshKey]);

  async function download(report: string) {
    setDownloading(report);
    setError(null);
    try {
      await downloadFile(`/api/v1/reports/${report}.csv`, user, `talentorbit-${report}.csv`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Download failed.");
    } finally {
      setDownloading(null);
    }
  }

  return (
    <div className="space-y-6">
      {error && <Alert tone="error">{error}</Alert>}

      <Panel title="Downloads" description="CSV exports include only your own jobs and candidates.">
        <div className="grid gap-3 md:grid-cols-3">
          {DOWNLOADS.map((item) => (
            <div key={item.report} className="flex flex-col justify-between rounded-xl border border-slate-200 p-4">
              <div>
                <p className="font-semibold text-slate-900">{item.label}</p>
                <p className="mt-1 text-sm text-slate-500">{item.description}</p>
              </div>
              <button type="button" onClick={() => void download(item.report)} disabled={downloading !== null} className={`${buttonStyles.secondary} mt-4`}>
                <Download size={16} aria-hidden="true" />
                {downloading === item.report ? "Preparing…" : "Download CSV"}
              </button>
            </div>
          ))}
        </div>
      </Panel>

      <Panel title="Job-wise statistics">
        {!stats && !error && <Spinner label="Loading statistics…" />}
        {stats && stats.length === 0 && <EmptyState title="No data yet" message="Statistics appear once job openings exist." />}
        {stats && stats.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[860px] text-left text-sm">
              <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th scope="col" className="py-2 pr-3">Job</th>
                  {["Positions", "Evaluated", "Avg ATS", "Qualified", "Invited", "Completed", "Passed", "Offers", "Accepted"].map((h) => (
                    <th key={h} scope="col" className="py-2 pr-3 text-right">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 tabular-nums">
                {stats.map((row) => (
                  <tr key={row.job_id}>
                    <td className="py-3 pr-3">
                      <p className="font-medium text-slate-900">{row.job_title}</p>
                      <StatusBadge status={row.is_active ? "active" : "closed"} />
                    </td>
                    <td className="py-3 pr-3 text-right">{row.allocated_positions}/{row.total_positions}</td>
                    <td className="py-3 pr-3 text-right">{row.applications_evaluated}</td>
                    <td className="py-3 pr-3 text-right">{row.average_ats_score ?? "—"}</td>
                    <td className="py-3 pr-3 text-right">{row.ats_qualified}</td>
                    <td className="py-3 pr-3 text-right">{row.assessments_invited}</td>
                    <td className="py-3 pr-3 text-right">{row.assessments_completed}</td>
                    <td className="py-3 pr-3 text-right">{row.assessments_passed}</td>
                    <td className="py-3 pr-3 text-right">{row.offers_sent}</td>
                    <td className="py-3 pr-3 text-right font-semibold text-slate-900">{row.offers_accepted}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}
