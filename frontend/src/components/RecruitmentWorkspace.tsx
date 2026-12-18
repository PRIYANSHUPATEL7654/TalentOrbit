import { useCallback, useEffect, useState } from "react";
import type { User as FirebaseUser } from "firebase/auth";
import { BarChart3, BriefcaseBusiness, FileText, LayoutDashboard, RefreshCw, Send, Users } from "lucide-react";
import type { LucideIcon } from "lucide-react";

import { apiRequest } from "../lib/api";
import { buttonStyles } from "./styles";
import { Alert, Spinner } from "./ui";
import CandidatesTab from "./workspace/CandidatesTab";
import JobsTab from "./workspace/JobsTab";
import OffersTab from "./workspace/OffersTab";
import OverviewTab from "./workspace/OverviewTab";
import ReportsTab from "./workspace/ReportsTab";
import type { DashboardSummary, Job } from "./workspace/types";

type TabId = "overview" | "jobs" | "candidates" | "offers" | "reports";

const TABS: { id: TabId; label: string; icon: LucideIcon }[] = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "jobs", label: "Jobs", icon: BriefcaseBusiness },
  { id: "candidates", label: "Candidates", icon: Users },
  { id: "offers", label: "Offers", icon: Send },
  { id: "reports", label: "Reports", icon: BarChart3 },
];

function tabFromHash(): TabId {
  const hash = window.location.hash.replace("#", "");
  return TABS.some((tab) => tab.id === hash) ? (hash as TabId) : "overview";
}

type SyncResult = {
  status: string;
  new_messages_registered: number;
  resumes_processed: number;
  matches_evaluated: number;
  failed_messages: number;
  attachment_processing_failed_messages: number;
};

type WorkspaceData = { summary: DashboardSummary; jobs: Job[] };

async function fetchWorkspace(user: FirebaseUser): Promise<WorkspaceData> {
  const [summary, jobs] = await Promise.all([
    apiRequest<DashboardSummary>("/api/v1/dashboard/summary", { user }),
    apiRequest<Job[]>("/api/v1/jobs", { user }),
  ]);
  return { summary, jobs };
}

export default function RecruitmentWorkspace({ firebaseUser }: { firebaseUser: FirebaseUser }) {
  const [tab, setTab] = useState<TabId>(tabFromHash);
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [connecting, setConnecting] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  const apply = useCallback((data: WorkspaceData) => {
    setSummary(data.summary);
    setJobs(data.jobs);
    setError(null);
    setRefreshKey((key) => key + 1);
  }, []);

  const load = useCallback(async () => {
    try {
      apply(await fetchWorkspace(firebaseUser));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load the recruitment workspace.");
    }
  }, [apply, firebaseUser]);

  useEffect(() => {
    let cancelled = false;
    fetchWorkspace(firebaseUser)
      .then((data) => !cancelled && apply(data))
      .catch((err) => !cancelled && setError(err instanceof Error ? err.message : "Unable to load the recruitment workspace."))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [apply, firebaseUser]);

  useEffect(() => {
    const onHash = () => setTab(tabFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  function selectTab(next: TabId) {
    window.history.replaceState(null, "", `#${next}`);
    setTab(next);
  }

  async function handleChanged(message: string) {
    setNotice(message);
    await load();
  }

  async function connectGmail() {
    setConnecting(true);
    setError(null);
    try {
      const data = await apiRequest<{ authorization_url: string }>("/api/v1/gmail/connect", { user: firebaseUser });
      window.location.assign(data.authorization_url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start Gmail authorization.");
      setConnecting(false);
    }
  }

  async function syncGmail() {
    setSyncing(true);
    setError(null);
    setNotice(null);
    try {
      const result = await apiRequest<SyncResult>("/api/v1/gmail/sync", { method: "POST", user: firebaseUser });
      const parts = [
        `${result.new_messages_registered} new message(s)`,
        `${result.resumes_processed} resume(s) processed`,
        `${result.matches_evaluated} ATS evaluation(s)`,
      ];
      const failed = result.failed_messages + result.attachment_processing_failed_messages;
      if (failed) parts.push(`${failed} failed and will be retried automatically`);
      setNotice(`Synchronization ${result.status === "completed" ? "complete" : "finished with errors"}: ${parts.join(", ")}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Gmail synchronization failed.");
    } finally {
      setSyncing(false);
      await load();
    }
  }

  if (loading) return <Spinner label="Loading recruitment workspace…" />;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-800">
      <div className="border-b border-slate-200 bg-white">
        <div className="mx-auto max-w-7xl px-4 sm:px-8">
          <div className="flex flex-col gap-3 py-5 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-center gap-3">
              <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-blue-600 text-white">
                <FileText size={20} aria-hidden="true" />
              </span>
              <div>
                <h1 className="text-xl font-bold text-slate-900">Recruitment workspace</h1>
                <p className="text-sm text-slate-500">Automated screening, assessment and offers.</p>
              </div>
            </div>
            <button type="button" onClick={() => void load()} className={buttonStyles.secondary}>
              <RefreshCw size={16} aria-hidden="true" /> Refresh
            </button>
          </div>
          <nav aria-label="Workspace sections" className="-mb-px flex gap-1 overflow-x-auto">
            {TABS.map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                type="button"
                onClick={() => selectTab(id)}
                aria-current={tab === id ? "page" : undefined}
                className={`flex shrink-0 items-center gap-2 border-b-2 px-4 py-3 text-sm font-medium transition ${
                  tab === id ? "border-blue-600 text-blue-700" : "border-transparent text-slate-500 hover:text-slate-800"
                }`}
              >
                <Icon size={16} aria-hidden="true" />
                {label}
              </button>
            ))}
          </nav>
        </div>
      </div>

      <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-8">
        {error && <Alert tone="error">{error}</Alert>}
        {notice && <Alert tone="success">{notice}</Alert>}

        {tab === "overview" && summary && (
          <OverviewTab summary={summary} onConnect={() => void connectGmail()} onSync={() => void syncGmail()} connecting={connecting} syncing={syncing} />
        )}
        {tab === "jobs" && <JobsTab jobs={jobs} user={firebaseUser} onChanged={handleChanged} />}
        {tab === "candidates" && <CandidatesTab jobs={jobs} user={firebaseUser} refreshKey={refreshKey} />}
        {tab === "offers" && <OffersTab user={firebaseUser} refreshKey={refreshKey} />}
        {tab === "reports" && <ReportsTab user={firebaseUser} refreshKey={refreshKey} />}
      </main>
    </div>
  );
}
