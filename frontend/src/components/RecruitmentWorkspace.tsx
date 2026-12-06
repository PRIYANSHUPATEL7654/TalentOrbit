
import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import type { User as FirebaseUser } from "firebase/auth";
import {
  Activity,
  BriefcaseBusiness,
  CheckCircle2,
  Clock3,
  Mail,
  MapPin,
  Plus,
  RefreshCw,
  Users,
  XCircle,
} from "lucide-react";

type RecruitmentWorkspaceProps = {
  firebaseUser: FirebaseUser;
};

type Job = {
  id: number;
  title: string;
  description: string;
  required_skills: string[];
  minimum_experience: number;
  total_positions: number;
  allocated_positions: number;
  available_positions: number;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string;
  salary_period: string;
  employment_type: string;
  location: string | null;
  ats_min_score: number;
  assessment_pass_score: number;
  assessment_question_count: number;
  assessment_duration_minutes: number;
  is_active: boolean;
  created_at: string;
};

type ResumeIntake = {
  id: number;
  full_name: string | null;
  email: string | null;
  phone: string | null;
  skills: string[];
  experience_years: number | null;
  education: string | null;
  processing_status: string;
  processing_error: string | null;
  created_at: string;
};

type DashboardSummary = {
  jobs: {
    total: number;
    active: number;
    closed: number;
  };
  applicants: {
    unique: number;
    resume_versions: number;
  };
  matching: {
    pending: number;
    completed: number;
    failed: number;
  };
  candidates: {
    assessment_pending: number;
    assessment_started: number;
    assessment_passed: number;
    assessment_failed: number;
    ats_rejected: number;
  };
  assessments: {
    created: number;
    sent: number;
    started: number;
    submitted: number;
    expired: number;
  };
  gmail: {
    connected: boolean;
    gmail_address: string | null;
    connected_at: string | null;
  };
};

type SyncResult = {
  new_messages_registered: number;
  resumes_processed: number;
  matches_evaluated: number;
};

type JobForm = {
  title: string;
  description: string;
  required_skills: string;
  minimum_experience: string;
  total_positions: string;
  salary_min: string;
  salary_max: string;
  salary_currency: string;
  salary_period: string;
  employment_type: string;
  location: string;
  ats_min_score: string;
  assessment_pass_score: string;
  assessment_question_count: string;
  assessment_duration_minutes: string;
  offer_validity_days: string;
};

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

const initialJobForm: JobForm = {
  title: "",
  description: "",
  required_skills: "",
  minimum_experience: "0",
  total_positions: "1",
  salary_min: "",
  salary_max: "",
  salary_currency: "INR",
  salary_period: "year",
  employment_type: "full-time",
  location: "",
  ats_min_score: "70",
  assessment_pass_score: "70",
  assessment_question_count: "45",
  assessment_duration_minutes: "60",
  offer_validity_days: "7",
};

function formatDate(value: string | null | undefined) {
  if (!value) return "Not available";

  const date = new Date(value);

  return Number.isNaN(date.getTime())
    ? "Not available"
    : date.toLocaleString();
}

function formatLabel(value: string) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function Metric({
  label,
  value,
  detail,
  icon: Icon,
}: {
  label: string;
  value: number;
  detail: string;
  icon: typeof Users;
}) {
  return (
    <article className="rounded-2xl border border-slate-200 bg-white p-5">
      <div className="flex items-center justify-between">
        <p className="text-sm font-medium text-slate-500">{label}</p>
        <Icon size={20} className="text-slate-400" />
      </div>
      <p className="mt-3 text-3xl font-bold text-slate-900">{value}</p>
      <p className="mt-1 text-xs text-slate-500">{detail}</p>
    </article>
  );
}

function PipelineItem({
  label,
  value,
  color = "bg-blue-500",
}: {
  label: string;
  value: number;
  color?: string;
}) {
  return (
    <div className="flex items-center justify-between gap-4 py-3">
      <div className="flex min-w-0 items-center gap-3">
        <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${color}`} />
        <span className="truncate text-sm text-slate-700">{label}</span>
      </div>
      <span className="font-semibold tabular-nums text-slate-900">{value}</span>
    </div>
  );
}

function RecruitmentWorkspace({
  firebaseUser,
}: RecruitmentWorkspaceProps) {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [resumes, setResumes] = useState<ResumeIntake[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [savingJob, setSavingJob] = useState(false);
  const [updatingJobId, setUpdatingJobId] = useState<number | null>(null);
  const [showJobForm, setShowJobForm] = useState(false);
  const [jobForm, setJobForm] = useState<JobForm>(initialJobForm);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const getAuthHeaders = useCallback(async () => {
    const token = await firebaseUser.getIdToken();

    return {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    };
  }, [firebaseUser]);

  const loadWorkspace = useCallback(async (showLoader = false) => {
    try {
      const headers = await getAuthHeaders();
      if (showLoader) setRefreshing(true);
      setError(null);

      const [summaryResponse, jobsResponse, resumesResponse] =
        await Promise.all([
          fetch(`${API_BASE_URL}/api/v1/dashboard/summary`, { headers }),
          fetch(`${API_BASE_URL}/api/v1/jobs`, { headers }),
          fetch(`${API_BASE_URL}/api/v1/resume-intakes`, { headers }),
        ]);

      if (!summaryResponse.ok) {
        throw new Error("Could not load dashboard summary.");
      }

      if (!jobsResponse.ok) {
        throw new Error("Could not load job openings.");
      }

      if (!resumesResponse.ok) {
        throw new Error("Could not load recent applications.");
      }

      const [summaryData, jobsData, resumesData] = await Promise.all([
        summaryResponse.json() as Promise<DashboardSummary>,
        jobsResponse.json() as Promise<Job[]>,
        resumesResponse.json() as Promise<ResumeIntake[]>,
      ]);

      setSummary(summaryData);
      setJobs(jobsData);
      setResumes(resumesData);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to load the recruitment dashboard.",
      );
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [getAuthHeaders]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadWorkspace();
    }, 0);

    return () => window.clearTimeout(timer);
  }, [loadWorkspace]);

  async function handleConnectGmail() {
    setConnecting(true);
    setError(null);

    try {
      const headers = await getAuthHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/v1/gmail/connect`,
        { headers },
      );

      const data = await response.json();

      if (!response.ok || !data.authorization_url) {
        throw new Error(data.detail || "Could not start Gmail authorization.");
      }

      window.location.assign(data.authorization_url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Gmail connection failed.");
      setConnecting(false);
    }
  }

  async function handleGmailSync() {
    setSyncing(true);
    setError(null);
    setNotice(null);

    try {
      const headers = await getAuthHeaders();
      const response = await fetch(`${API_BASE_URL}/api/v1/gmail/sync`, {
        method: "POST",
        headers,
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Gmail synchronization failed.");
      }

      const result = data as SyncResult;

      setNotice(
        `Sync completed: ${result.new_messages_registered} new emails, ` +
        `${result.resumes_processed} resumes processed, and ` +
        `${result.matches_evaluated} evaluations completed.`,
      );

      await loadWorkspace();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Gmail synchronization failed.");
    } finally {
      setSyncing(false);
    }
  }

  async function handleCreateJob(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSavingJob(true);
    setError(null);
    setNotice(null);

    try {
      const headers = await getAuthHeaders();

      const payload = {
        title: jobForm.title.trim(),
        description: jobForm.description.trim(),
        required_skills: jobForm.required_skills
          .split(",")
          .map((skill) => skill.trim())
          .filter(Boolean),
        minimum_experience: Number(jobForm.minimum_experience),
        total_positions: Number(jobForm.total_positions),
        salary_min: jobForm.salary_min ? Number(jobForm.salary_min) : null,
        salary_max: jobForm.salary_max ? Number(jobForm.salary_max) : null,
        salary_currency: jobForm.salary_currency,
        salary_period: jobForm.salary_period,
        employment_type: jobForm.employment_type,
        location: jobForm.location.trim() || null,
        ats_min_score: Number(jobForm.ats_min_score),
        assessment_pass_score: Number(jobForm.assessment_pass_score),
        assessment_question_count: Number(jobForm.assessment_question_count),
        assessment_duration_minutes: Number(jobForm.assessment_duration_minutes),
        offer_validity_days: Number(jobForm.offer_validity_days),
      };

      const response = await fetch(`${API_BASE_URL}/api/v1/jobs`, {
        method: "POST",
        headers,
        body: JSON.stringify(payload),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Could not create job opening.");
      }

      setNotice("Job opening created successfully.");
      setJobForm(initialJobForm);
      setShowJobForm(false);
      await loadWorkspace();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create job.");
    } finally {
      setSavingJob(false);
    }
  }

  async function handleJobStatus(job: Job) {
    const nextStatus = !job.is_active;
    const action = nextStatus ? "reopen" : "close";

    if (!window.confirm(`Are you sure you want to ${action} "${job.title}"?`)) {
      return;
    }

    setUpdatingJobId(job.id);
    setError(null);
    setNotice(null);

    try {
      const headers = await getAuthHeaders();
      const response = await fetch(
        `${API_BASE_URL}/api/v1/jobs/${job.id}`,
        {
          method: "PATCH",
          headers,
          body: JSON.stringify({ is_active: nextStatus }),
        },
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || `Could not ${action} job.`);
      }

      setNotice(data.message || `Job ${action}d successfully.`);
      await loadWorkspace();
    } catch (err) {
      setError(err instanceof Error ? err.message : `Could not ${action} job.`);
    } finally {
      setUpdatingJobId(null);
    }
  }

  function updateJobField<K extends keyof JobForm>(key: K, value: JobForm[K]) {
    setJobForm((previous) => ({ ...previous, [key]: value }));
  }


  if (loading) {
    return (
      <div className="flex min-h-96 items-center justify-center gap-3 text-sm text-slate-500">
        <RefreshCw className="animate-spin" size={20} />
        Loading recruitment dashboard...
      </div>
    );
  }

  const pipeline = summary?.candidates;
  const assessments = summary?.assessments;
  const matching = summary?.matching;

  return (
    <main className="min-h-screen bg-slate-50 px-4 py-6 sm:px-6 lg:px-8">
      <div className="mx-auto max-w-7xl space-y-6">
        <header className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
          <div>
            <p className="text-sm font-semibold uppercase tracking-wider text-blue-700">
              TalentOrbit
            </p>
            <h1 className="mt-1 text-2xl font-bold text-slate-900 sm:text-3xl">
              Recruitment dashboard
            </h1>
            <p className="mt-1 text-sm text-slate-500">
              Monitor recruitment activity and manage job openings.
            </p>
          </div>

          <button
            type="button"
            onClick={() => void loadWorkspace(true)}
            disabled={refreshing}
            className="inline-flex items-center justify-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-60"
          >
            <RefreshCw size={16} className={refreshing ? "animate-spin" : ""} />
            Refresh dashboard
          </button>
        </header>

        {error && (
          <div role="alert" className="flex items-start gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
            <XCircle size={18} className="mt-0.5 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {notice && (
          <div role="status" className="flex items-start gap-3 rounded-xl border border-green-200 bg-green-50 p-4 text-sm text-green-800">
            <CheckCircle2 size={18} className="mt-0.5 shrink-0" />
            <span>{notice}</span>
          </div>
        )}

        <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Metric
            label="Total applicants"
            value={summary?.applicants.unique ?? 0}
            detail={`${summary?.applicants.resume_versions ?? 0} resume versions received`}
            icon={Users}
          />
          <Metric
            label="Active openings"
            value={summary?.jobs.active ?? 0}
            detail={`${summary?.jobs.closed ?? 0} closed openings`}
            icon={BriefcaseBusiness}
          />
          <Metric
            label="Completed evaluations"
            value={matching?.completed ?? 0}
            detail={`${matching?.pending ?? 0} matching tasks pending`}
            icon={Activity}
          />
          <Metric
            label="Assessments submitted"
            value={assessments?.submitted ?? 0}
            detail={`${assessments?.started ?? 0} currently started`}
            icon={CheckCircle2}
          />
        </section>

        <section className="grid gap-6 lg:grid-cols-3">
          <article className="rounded-2xl border border-slate-200 bg-white p-5 lg:col-span-2">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="font-semibold text-slate-900">Candidate pipeline</h2>
                <p className="mt-1 text-sm text-slate-500">
                  Current recruitment processing stages.
                </p>
              </div>
              <Activity className="text-slate-400" size={21} />
            </div>

            <div className="mt-4 divide-y divide-slate-100">
              <PipelineItem label="Resume matching pending" value={matching?.pending ?? 0} color="bg-amber-400" />
              <PipelineItem label="Matching completed" value={matching?.completed ?? 0} color="bg-blue-500" />
              <PipelineItem label="Matching failed" value={matching?.failed ?? 0} color="bg-red-500" />
              <PipelineItem label="Assessment invitations pending" value={pipeline?.assessment_pending ?? 0} color="bg-indigo-500" />
              <PipelineItem label="Assessments in progress" value={pipeline?.assessment_started ?? 0} color="bg-amber-500" />
              <PipelineItem label="Assessments passed" value={pipeline?.assessment_passed ?? 0} color="bg-green-500" />
              <PipelineItem label="Assessments failed" value={pipeline?.assessment_failed ?? 0} color="bg-red-500" />
              <PipelineItem label="ATS rejected" value={pipeline?.ats_rejected ?? 0} color="bg-slate-400" />
            </div>
          </article>

          <article className="rounded-2xl border border-slate-200 bg-white p-5">
            <h2 className="font-semibold text-slate-900">Gmail integration</h2>
            <p className="mt-1 text-sm text-slate-500">
              Dedicated recruitment mailbox.
            </p>

            <div className="mt-5 rounded-xl bg-slate-50 p-4">
              <div className="flex items-center gap-2">
                <span className={`h-2.5 w-2.5 rounded-full ${summary?.gmail.connected ? "bg-green-500" : "bg-red-500"}`} />
                <span className="text-sm font-semibold text-slate-800">
                  {summary?.gmail.connected ? "Connected" : "Not connected"}
                </span>
              </div>
              <p className="mt-3 break-all text-sm text-slate-600">
                {summary?.gmail.gmail_address || "No Gmail account connected"}
              </p>
              {summary?.gmail.connected_at && (
                <p className="mt-2 text-xs text-slate-500">
                  Connected {formatDate(summary.gmail.connected_at)}
                </p>
              )}
            </div>

            <div className="mt-4 space-y-2">
              {summary?.gmail.connected ? (
                <>
                  <button
                    type="button"
                    onClick={() => void handleGmailSync()}
                    disabled={syncing}
                    className="flex w-full items-center justify-center gap-2 rounded-xl bg-blue-700 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-60"
                  >
                    <RefreshCw size={16} className={syncing ? "animate-spin" : ""} />
                    {syncing ? "Synchronizing..." : "Synchronize Gmail"}
                  </button>
                  <button
  type="button"
  onClick={() => void handleConnectGmail()}
  disabled={connecting}
  className="flex w-full items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60"
>
  <Mail size={16} />
  {connecting ? "Reconnecting..." : "Reconnect Gmail"}
</button>
                  <p className="text-center text-xs text-slate-500">
                    Sync checks for new recruitment applications.
                  </p>
                </>
              ) : (
                <button
                  type="button"
                  onClick={() => void handleConnectGmail()}
                  disabled={connecting}
                  className="flex w-full items-center justify-center gap-2 rounded-xl bg-blue-700 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-60"
                >
                  <Mail size={16} />
                  {connecting ? "Connecting..." : "Connect Gmail"}
                </button>
              )}
            </div>
          </article>
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-5">
          <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
            <div>
              <h2 className="font-semibold text-slate-900">Job openings</h2>
              <p className="mt-1 text-sm text-slate-500">
                Create, close, and reopen recruitment positions.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setShowJobForm((value) => !value)}
              className="inline-flex items-center justify-center gap-2 rounded-xl bg-blue-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-800"
            >
              {showJobForm ? <XCircle size={17} /> : <Plus size={17} />}
              {showJobForm ? "Cancel" : "Create job opening"}
            </button>
          </div>

          {showJobForm && (
            <form onSubmit={handleCreateJob} className="mt-6 space-y-5 rounded-xl border border-slate-200 bg-slate-50 p-4 sm:p-5">
              <h3 className="font-semibold text-slate-900">New job configuration</h3>

              <div className="grid gap-4 sm:grid-cols-2">
                <label className="text-sm font-medium text-slate-700">
                  Job title *
                  <input required minLength={2} maxLength={150} value={jobForm.title} onChange={(e) => updateJobField("title", e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5" placeholder="AI/ML Engineer" />
                </label>

                <label className="text-sm font-medium text-slate-700">
                  Required skills * (comma separated)
                  <input required value={jobForm.required_skills} onChange={(e) => updateJobField("required_skills", e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5" placeholder="Python, Machine Learning, SQL" />
                </label>

                <label className="text-sm font-medium text-slate-700 sm:col-span-2">
                  Job description *
                  <textarea required minLength={10} rows={4} value={jobForm.description} onChange={(e) => updateJobField("description", e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5" placeholder="Describe the role, responsibilities, and qualifications..." />
                </label>

                <label className="text-sm font-medium text-slate-700">
                  Location
                  <input value={jobForm.location} onChange={(e) => updateJobField("location", e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5" placeholder="Ahmedabad / Remote" />
                </label>

                <label className="text-sm font-medium text-slate-700">
                  Employment type
                  <select value={jobForm.employment_type} onChange={(e) => updateJobField("employment_type", e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5">
                    <option value="full-time">Full-time</option>
                    <option value="part-time">Part-time</option>
                    <option value="contract">Contract</option>
                    <option value="internship">Internship</option>
                  </select>
                </label>

                <label className="text-sm font-medium text-slate-700">
                  Minimum experience (years)
                  <input type="number" min="0" step="0.5" value={jobForm.minimum_experience} onChange={(e) => updateJobField("minimum_experience", e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5" />
                </label>

                <label className="text-sm font-medium text-slate-700">
                  Total positions *
                  <input required type="number" min="1" value={jobForm.total_positions} onChange={(e) => updateJobField("total_positions", e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5" />
                </label>

                <label className="text-sm font-medium text-slate-700">
                  Minimum salary
                  <input type="number" min="0" value={jobForm.salary_min} onChange={(e) => updateJobField("salary_min", e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5" placeholder="e.g. 300000" />
                </label>

                <label className="text-sm font-medium text-slate-700">
                  Maximum salary
                  <input type="number" min="0" value={jobForm.salary_max} onChange={(e) => updateJobField("salary_max", e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5" placeholder="e.g. 600000" />
                </label>

                <label className="text-sm font-medium text-slate-700">
                  Salary currency
                  <select value={jobForm.salary_currency} onChange={(e) => updateJobField("salary_currency", e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5">
                    <option value="INR">INR</option>
                    <option value="USD">USD</option>
                    <option value="EUR">EUR</option>
                  </select>
                </label>

                <label className="text-sm font-medium text-slate-700">
                  Salary period
                  <select value={jobForm.salary_period} onChange={(e) => updateJobField("salary_period", e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5">
                    <option value="year">Per year</option>
                    <option value="month">Per month</option>
                  </select>
                </label>
              </div>

              <div className="border-t border-slate-200 pt-4">
                <h4 className="mb-3 text-sm font-semibold text-slate-800">Automated evaluation settings</h4>
                <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                  {([
                    ["ats_min_score", "ATS minimum score", 0, 100],
                    ["assessment_pass_score", "Assessment pass score", 0, 100],
                    ["assessment_question_count", "Assessment questions", 1, 100],
                    ["assessment_duration_minutes", "Assessment duration (minutes)", 1, 300],
                  ] as const).map(([key, label, min, max]) => (
                    <label key={key} className="text-sm font-medium text-slate-700">
                      {label}
                      <input required type="number" min={min} max={max} value={jobForm[key]} onChange={(e) => updateJobField(key, e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5" />
                    </label>
                  ))}
                </div>
              </div>

              <label className="block max-w-xs text-sm font-medium text-slate-700">
                Offer validity (days)
                <input required type="number" min="1" value={jobForm.offer_validity_days} onChange={(e) => updateJobField("offer_validity_days", e.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5" />
              </label>

              <div className="flex flex-wrap justify-end gap-3">
                <button type="button" onClick={() => setShowJobForm(false)} className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700">
                  Cancel
                </button>
                <button type="submit" disabled={savingJob} className="rounded-xl bg-blue-700 px-5 py-2.5 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-60">
                  {savingJob ? "Creating..." : "Create opening"}
                </button>
              </div>
            </form>
          )}

          <div className="mt-6 space-y-3">
            {jobs.length === 0 ? (
              <p className="rounded-xl bg-slate-50 p-6 text-center text-sm text-slate-500">
                No job openings yet. Create your first opening to start recruitment.
              </p>
            ) : (
              jobs.map((job) => (
                <article key={job.id} className="rounded-xl border border-slate-200 p-4">
                  <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-start">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="font-semibold text-slate-900">{job.title}</h3>
                        <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${job.is_active ? "bg-green-50 text-green-700" : "bg-slate-100 text-slate-600"}`}>
                          {job.is_active ? "Active" : "Closed"}
                        </span>
                      </div>
                      <p className="mt-2 line-clamp-2 text-sm text-slate-600">{job.description}</p>
                      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-2 text-xs text-slate-500">
                        <span>{job.available_positions ?? job.total_positions - job.allocated_positions} positions available</span>
                        <span>{job.minimum_experience} years experience</span>
                        {job.location && <span className="inline-flex items-center gap-1"><MapPin size={13} />{job.location}</span>}
                        <span>ATS threshold: {job.ats_min_score ?? 70}</span>
                      </div>
                      <div className="mt-3 flex flex-wrap gap-1.5">
                        {(job.required_skills || []).map((skill) => (
                          <span key={skill} className="rounded-md bg-slate-100 px-2 py-1 text-xs text-slate-600">{skill}</span>
                        ))}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => void handleJobStatus(job)}
                      disabled={updatingJobId === job.id}
                      className={`shrink-0 rounded-lg border px-3 py-2 text-sm font-semibold disabled:opacity-60 ${job.is_active ? "border-red-200 text-red-700 hover:bg-red-50" : "border-green-200 text-green-700 hover:bg-green-50"}`}
                    >
                      {updatingJobId === job.id ? "Updating..." : job.is_active ? "Close opening" : "Reopen opening"}
                    </button>
                  </div>
                </article>
              ))
            )}
          </div>
        </section>

        <section className="grid gap-6 lg:grid-cols-2">
          <article className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="flex items-center gap-2">
              <Users size={20} className="text-slate-400" />
              <h2 className="font-semibold text-slate-900">Recent applications</h2>
            </div>
            <p className="mt-1 text-sm text-slate-500">
              Latest processed resume records.
            </p>

            <div className="mt-4 space-y-3">
              {resumes.length === 0 ? (
                <p className="rounded-xl bg-slate-50 p-5 text-sm text-slate-500">
                  No resume records are available yet.
                </p>
              ) : (
                resumes.slice(0, 6).map((resume) => (
                  <div key={resume.id} className="flex items-center justify-between gap-3 rounded-xl border border-slate-100 p-3">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-slate-800">
                        {resume.full_name || "Name not extracted"}
                      </p>
                      <p className="mt-1 truncate text-xs text-slate-500">
                        {resume.email || "Email not extracted"}
                      </p>
                      <p className="mt-1 text-xs text-slate-400">
                        {formatDate(resume.created_at)}
                      </p>
                    </div>
                    <span className="shrink-0 rounded-lg bg-blue-50 px-2.5 py-1.5 text-xs font-medium text-blue-700">
                      {formatLabel(resume.processing_status)}
                    </span>
                  </div>
                ))
              )}
            </div>
          </article>

          <article className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="flex items-center gap-2">
              <Clock3 size={20} className="text-slate-400" />
              <h2 className="font-semibold text-slate-900">Assessment activity</h2>
            </div>
            <p className="mt-1 text-sm text-slate-500">
              Assessment lifecycle counts.
            </p>

            <div className="mt-4 divide-y divide-slate-100">
              <PipelineItem label="Created" value={assessments?.created ?? 0} />
              <PipelineItem label="Sent" value={assessments?.sent ?? 0} color="bg-blue-500" />
              <PipelineItem label="Started" value={assessments?.started ?? 0} color="bg-amber-500" />
              <PipelineItem label="Submitted" value={assessments?.submitted ?? 0} color="bg-green-500" />
              <PipelineItem label="Expired" value={assessments?.expired ?? 0} color="bg-red-500" />
            </div>
          </article>
        </section>

        <footer className="flex flex-col justify-between gap-2 border-t border-slate-200 py-4 text-xs text-slate-500 sm:flex-row">
          <span>TalentOrbit recruitment workspace</span>
          <span>
            {summary?.jobs.total ?? 0} total openings · {summary?.applicants.unique ?? 0} unique applicants
          </span>
        </footer>
      </div>
    </main>
  );
}

export default RecruitmentWorkspace;
