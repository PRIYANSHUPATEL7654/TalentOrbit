import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock3,
  EyeOff,
  FileText,
  LoaderCircle,
  Maximize,
  ShieldCheck,
  XCircle,
} from "lucide-react";

import { ApiError, apiRequest } from "./lib/api";

type Question = { question: string; options: string[]; topic?: string | null };

type IntegrityPolicy = {
  max_violations: number;
  violation_count: number;
  remaining_violations: number;
  monitored_events: string[];
  not_collected: string[];
};

type AssessmentData = {
  status: "created" | "sent" | "started";
  job_title: string;
  candidate_name?: string;
  question_count: number;
  duration_minutes: number;
  pass_score: number;
  remaining_seconds: number | null;
  saved_answers: Record<string, number>;
  integrity_policy: IntegrityPolicy;
  questions: Question[];
};

type AssessmentResult = {
  status: string;
  score: number;
  passed: boolean;
  pass_score: number;
  question_count: number;
};

type IntegrityResponse = {
  action: "warning" | "final_warning" | "terminated" | "ignored_duplicate";
  status: string;
  violation_count: number;
  max_violations: number;
  remaining_violations: number;
};

type PageState = "loading" | "intro" | "active" | "submitting" | "result" | "closed" | "error";

type IntegrityEvent = "tab_hidden" | "window_blur" | "fullscreen_exit";

const AUTOSAVE_DELAY_MS = 1500;
const CLIENT_EVENT_THROTTLE_MS = 1000;

function formatTime(totalSeconds: number): string {
  const safe = Math.max(0, totalSeconds);
  const minutes = Math.floor(safe / 60);
  const seconds = safe % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

function storageKey(token: string) {
  return `talentorbit-assessment-${token.slice(0, 16)}`;
}

function readLocalAnswers(token: string): Record<string, number> {
  try {
    const saved = localStorage.getItem(storageKey(token));
    return saved ? (JSON.parse(saved) as Record<string, number>) : {};
  } catch {
    return {};
  }
}

export default function CandidateAssessment({ token }: { token: string }) {
  const encoded = encodeURIComponent(token);
  const base = `/api/v1/assessments/${encoded}`;

  const [pageState, setPageState] = useState<PageState>("loading");
  const [assessment, setAssessment] = useState<AssessmentData | null>(null);
  const [answers, setAnswers] = useState<Record<string, number>>({});
  const [deadline, setDeadline] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [current, setCurrent] = useState(0);
  const [result, setResult] = useState<AssessmentResult | null>(null);
  const [message, setMessage] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [starting, setStarting] = useState(false);
  const [violations, setViolations] = useState({ count: 0, max: 3 });
  const [warning, setWarning] = useState<IntegrityResponse | null>(null);
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved" | "error">("idle");

  const answersRef = useRef(answers);
  const submitting = useRef(false);
  const lastEventAt = useRef(0);
  const wasFullscreen = useRef(false);
  const activeRef = useRef(false);

  useEffect(() => {
    answersRef.current = answers;
  }, [answers]);

  useEffect(() => {
    activeRef.current = pageState === "active";
  }, [pageState]);

  const closeWith = useCallback((text: string) => {
    setMessage(text);
    setPageState("closed");
    localStorage.removeItem(storageKey(token));
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
  }, [token]);

  const handleFailure = useCallback((error: unknown, fallback: string) => {
    if (error instanceof ApiError && (error.status === 409 || error.status === 404)) {
      closeWith(error.message);
      return;
    }
    setMessage(error instanceof Error ? error.message : fallback);
  }, [closeWith]);

  const submitAssessment = useCallback(async () => {
    if (submitting.current) return;
    submitting.current = true;
    setPageState("submitting");
    setMessage("");
    try {
      const data = await apiRequest<AssessmentResult>(`${base}/submit`, {
        method: "POST",
        body: { answers: answersRef.current },
      });
      setResult(data);
      setPageState("result");
      localStorage.removeItem(storageKey(token));
      if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    } catch (error) {
      submitting.current = false;
      if (error instanceof ApiError && error.status === 409) {
        closeWith(error.message);
        return;
      }
      setMessage(error instanceof Error ? error.message : "Could not submit. Please try again.");
      setPageState("active");
    }
  }, [base, closeWith, token]);

  // Initial load (also restores state after a refresh).
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await apiRequest<AssessmentData>(base);
        if (cancelled) return;
        setAssessment(data);
        setViolations({
          count: data.integrity_policy.violation_count,
          max: data.integrity_policy.max_violations,
        });
        if (data.status === "started") {
          const restored = { ...readLocalAnswers(token), ...data.saved_answers };
          setAnswers(restored);
          setDeadline(Date.now() + (data.remaining_seconds ?? 0) * 1000);
          setPageState("active");
        } else {
          setPageState("intro");
        }
      } catch (error) {
        if (cancelled) return;
        if (error instanceof ApiError && (error.status === 409 || error.status === 404)) {
          closeWith(
            error.status === 404
              ? "This assessment link is invalid. Please use the link from your invitation email."
              : error.message,
          );
        } else {
          setMessage(error instanceof Error ? error.message : "Could not load the assessment.");
          setPageState("error");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [base, closeWith, token]);

  // Countdown display; the server remains the source of truth.
  useEffect(() => {
    if (pageState !== "active") return;
    const timer = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(timer);
  }, [pageState]);

  const secondsLeft = deadline ? Math.max(0, Math.round((deadline - now) / 1000)) : 0;

  useEffect(() => {
    if (pageState === "active" && deadline && secondsLeft <= 0) {
      void submitAssessment();
    }
  }, [deadline, pageState, secondsLeft, submitAssessment]);

  // Debounced server autosave of the latest answers.
  useEffect(() => {
    if (pageState !== "active") return;
    localStorage.setItem(storageKey(token), JSON.stringify(answers));
    if (Object.keys(answers).length === 0) return;
    const timer = window.setTimeout(async () => {
      setSaveState("saving");
      try {
        await apiRequest(`${base}/answers`, { method: "PUT", body: { answers } });
        setSaveState("saved");
      } catch (error) {
        setSaveState("error");
        handleFailure(error, "Could not save answers.");
      }
    }, AUTOSAVE_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [answers, base, handleFailure, pageState, token]);

  const reportEvent = useCallback(async (eventType: IntegrityEvent) => {
    if (!activeRef.current || submitting.current) return;
    const nowMs = Date.now();
    if (nowMs - lastEventAt.current < CLIENT_EVENT_THROTTLE_MS) return;
    lastEventAt.current = nowMs;
    try {
      const data = await apiRequest<IntegrityResponse>(`${base}/integrity-events`, {
        method: "POST",
        body: {
          event_type: eventType,
          occurred_at: new Date().toISOString(),
          answers: answersRef.current,
        },
      });
      setViolations({ count: data.violation_count, max: data.max_violations });
      if (data.action === "terminated") {
        closeWith(
          "Your assessment was submitted automatically because the maximum number of integrity violations was reached. Your saved answers were recorded.",
        );
      } else if (data.action !== "ignored_duplicate") {
        setWarning(data);
      }
    } catch (error) {
      handleFailure(error, "Could not record the integrity event.");
    }
  }, [base, closeWith, handleFailure]);

  // Integrity monitoring: tab visibility, window focus and fullscreen only.
  useEffect(() => {
    if (pageState !== "active") return;
    const onVisibility = () => {
      if (document.visibilityState === "hidden") void reportEvent("tab_hidden");
    };
    const onBlur = () => void reportEvent("window_blur");
    const onFullscreen = () => {
      if (document.fullscreenElement) {
        wasFullscreen.current = true;
      } else if (wasFullscreen.current) {
        wasFullscreen.current = false;
        void reportEvent("fullscreen_exit");
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("blur", onBlur);
    document.addEventListener("fullscreenchange", onFullscreen);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("blur", onBlur);
      document.removeEventListener("fullscreenchange", onFullscreen);
    };
  }, [pageState, reportEvent]);

  async function startAssessment() {
    if (!accepted) return;
    setStarting(true);
    setMessage("");
    try {
      if (document.documentElement.requestFullscreen && !document.fullscreenElement) {
        await document.documentElement.requestFullscreen().catch(() => undefined);
      }
      const data = await apiRequest<{ remaining_seconds: number }>(`${base}/start`, {
        method: "POST",
        body: { accept_policy: true },
      });
      wasFullscreen.current = Boolean(document.fullscreenElement);
      setDeadline(Date.now() + data.remaining_seconds * 1000);
      setNow(Date.now());
      setAnswers({});
      setPageState("active");
    } catch (error) {
      handleFailure(error, "Could not start the assessment.");
    } finally {
      setStarting(false);
    }
  }

  function selectAnswer(questionIndex: number, optionIndex: number) {
    setAnswers((previous) => ({ ...previous, [String(questionIndex)]: optionIndex }));
  }

  function confirmSubmit() {
    const unanswered = (assessment?.question_count ?? 0) - Object.keys(answers).length;
    const text =
      unanswered > 0
        ? `You have ${unanswered} unanswered question(s). Submit anyway? You cannot change answers afterwards.`
        : "Submit your assessment? You cannot change answers afterwards.";
    if (window.confirm(text)) void submitAssessment();
  }

  // ------------------------------------------------------------------ views
  if (pageState === "loading") {
    return (
      <Shell>
        <div role="status" className="flex items-center justify-center gap-3 py-16 text-slate-600">
          <LoaderCircle className="animate-spin" size={22} aria-hidden="true" /> Loading your assessment…
        </div>
      </Shell>
    );
  }

  if (pageState === "closed" || pageState === "error") {
    return (
      <Shell>
        <div className="py-10 text-center">
          <XCircle className="mx-auto text-slate-400" size={44} aria-hidden="true" />
          <h1 className="mt-4 text-xl font-bold text-slate-900">
            {pageState === "error" ? "Something went wrong" : "Assessment unavailable"}
          </h1>
          <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-slate-600">{message}</p>
          {pageState === "error" && (
            <button type="button" onClick={() => window.location.reload()} className="mt-6 rounded-xl bg-blue-700 px-5 py-2.5 text-sm font-semibold text-white">
              Try again
            </button>
          )}
        </div>
      </Shell>
    );
  }

  if (pageState === "result" && result) {
    return (
      <Shell>
        <div className="py-8 text-center">
          {result.passed ? (
            <CheckCircle2 className="mx-auto text-emerald-600" size={48} aria-hidden="true" />
          ) : (
            <FileText className="mx-auto text-slate-500" size={48} aria-hidden="true" />
          )}
          <h1 className="mt-4 text-2xl font-bold text-slate-900">Assessment submitted</h1>
          <p className="mt-2 text-sm text-slate-600">
            Score <span className="font-semibold">{result.score}%</span> · passing score {result.pass_score}%
          </p>
          <p className="mx-auto mt-4 max-w-md text-sm leading-6 text-slate-600">
            {result.passed
              ? "Congratulations, you passed. You will receive an email with your offer details shortly."
              : "Thank you for completing the assessment. Unfortunately you did not reach the passing score this time."}
          </p>
        </div>
      </Shell>
    );
  }

  if (!assessment) return null;

  if (pageState === "intro") {
    const policy = assessment.integrity_policy;
    return (
      <Shell>
        <p className="text-sm font-semibold uppercase tracking-wider text-blue-700">Online assessment</p>
        <h1 className="mt-1 text-2xl font-bold text-slate-900">{assessment.job_title}</h1>
        {assessment.candidate_name && <p className="mt-1 text-sm text-slate-500">Candidate: {assessment.candidate_name}</p>}

        <dl className="mt-6 grid gap-3 sm:grid-cols-3">
          <Fact label="Questions" value={String(assessment.question_count)} />
          <Fact label="Duration" value={`${assessment.duration_minutes} minutes`} />
          <Fact label="Passing score" value={`${assessment.pass_score}%`} />
        </dl>

        <section className="mt-6 rounded-xl border border-amber-200 bg-amber-50 p-5" aria-labelledby="policy-title">
          <h2 id="policy-title" className="flex items-center gap-2 font-semibold text-amber-900">
            <ShieldCheck size={18} aria-hidden="true" /> Assessment integrity policy
          </h2>
          <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-amber-900">
            <li>The timer starts when you click Start and continues even if you close or refresh the page.</li>
            <li>The following are recorded as violations: {policy.monitored_events.join("; ").toLowerCase()}.</li>
            <li>1st violation: warning. 2nd: final warning. After {policy.max_violations} violations the assessment is submitted automatically and does not count as a pass.</li>
            <li>Your answers are saved automatically.</li>
            <li>We never use your {policy.not_collected.join(", ").toLowerCase()}.</li>
          </ul>
        </section>

        <label className="mt-5 flex items-start gap-3 text-sm text-slate-700">
          <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} className="mt-1 h-4 w-4 rounded border-slate-300" />
          I have read and accept the assessment integrity policy.
        </label>

        {message && <p role="alert" className="mt-4 rounded-lg bg-red-50 p-3 text-sm text-red-700">{message}</p>}

        <button
          type="button"
          onClick={() => void startAssessment()}
          disabled={!accepted || starting}
          className="mt-6 inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-700 px-5 py-3 text-sm font-semibold text-white hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50 sm:w-auto"
        >
          <Maximize size={16} aria-hidden="true" />
          {starting ? "Starting…" : "Start assessment"}
        </button>
      </Shell>
    );
  }

  const question = assessment.questions[current];
  const answeredCount = Object.keys(answers).length;
  const lowTime = secondsLeft <= 300;

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-4xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-slate-900">{assessment.job_title}</p>
            <p className="text-xs text-slate-500">
              {answeredCount}/{assessment.question_count} answered ·{" "}
              {saveState === "saving" ? "Saving…" : saveState === "saved" ? "All answers saved" : saveState === "error" ? "Save failed – retrying" : "Autosave on"}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <span className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-semibold ${violations.count ? "bg-amber-100 text-amber-800" : "bg-slate-100 text-slate-600"}`}>
              <EyeOff size={14} aria-hidden="true" /> {violations.count}/{violations.max} violations
            </span>
            <span
              aria-live="polite"
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-mono text-sm font-bold tabular-nums ${lowTime ? "bg-red-100 text-red-700" : "bg-blue-50 text-blue-800"}`}
            >
              <Clock3 size={15} aria-hidden="true" /> {formatTime(secondsLeft)}
            </span>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-4xl px-4 py-6">
        {message && <p role="alert" className="mb-4 rounded-lg bg-red-50 p-3 text-sm text-red-700">{message}</p>}

        <article className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Question {current + 1} of {assessment.question_count}
            {question.topic ? ` · ${question.topic}` : ""}
          </p>
          <h1 className="mt-2 text-lg font-semibold leading-7 text-slate-900">{question.question}</h1>
          <fieldset className="mt-5 space-y-3">
            <legend className="sr-only">Answer options</legend>
            {question.options.map((option, index) => {
              const selected = answers[String(current)] === index;
              return (
                <label
                  key={index}
                  className={`flex cursor-pointer items-start gap-3 rounded-xl border p-4 text-sm transition ${selected ? "border-blue-600 bg-blue-50 text-blue-900" : "border-slate-200 hover:border-slate-300 hover:bg-slate-50"}`}
                >
                  <input
                    type="radio"
                    name={`question-${current}`}
                    checked={selected}
                    onChange={() => selectAnswer(current, index)}
                    className="mt-0.5 h-4 w-4"
                  />
                  <span>{option}</span>
                </label>
              );
            })}
          </fieldset>

          <div className="mt-6 flex flex-wrap justify-between gap-3">
            <button type="button" onClick={() => setCurrent((v) => Math.max(0, v - 1))} disabled={current === 0} className="inline-flex items-center gap-1 rounded-xl border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700 disabled:opacity-40">
              <ChevronLeft size={16} aria-hidden="true" /> Previous
            </button>
            {current < assessment.question_count - 1 ? (
              <button type="button" onClick={() => setCurrent((v) => v + 1)} className="inline-flex items-center gap-1 rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white">
                Next <ChevronRight size={16} aria-hidden="true" />
              </button>
            ) : (
              <button type="button" onClick={confirmSubmit} disabled={pageState === "submitting"} className="rounded-xl bg-blue-700 px-5 py-2 text-sm font-semibold text-white disabled:opacity-60">
                {pageState === "submitting" ? "Submitting…" : "Submit assessment"}
              </button>
            )}
          </div>
        </article>

        <nav aria-label="Question navigator" className="mt-5 grid grid-cols-8 gap-2 sm:grid-cols-12">
          {assessment.questions.map((_, index) => (
            <button
              key={index}
              type="button"
              onClick={() => setCurrent(index)}
              aria-label={`Question ${index + 1}${answers[String(index)] !== undefined ? ", answered" : ""}`}
              aria-current={index === current ? "step" : undefined}
              className={`rounded-lg py-2 text-xs font-semibold ${index === current ? "bg-blue-700 text-white" : answers[String(index)] !== undefined ? "bg-emerald-100 text-emerald-800" : "bg-white text-slate-600 ring-1 ring-slate-200"}`}
            >
              {index + 1}
            </button>
          ))}
        </nav>

        <div className="mt-6 flex justify-end">
          <button type="button" onClick={confirmSubmit} disabled={pageState === "submitting"} className="rounded-xl border border-blue-700 px-5 py-2 text-sm font-semibold text-blue-700 disabled:opacity-60">
            Finish and submit
          </button>
        </div>
      </main>

      {warning && (
        <div role="alertdialog" aria-modal="true" aria-labelledby="warning-title" className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-xl">
            <AlertTriangle className={warning.action === "final_warning" ? "text-red-600" : "text-amber-500"} size={32} aria-hidden="true" />
            <h2 id="warning-title" className="mt-3 text-lg font-bold text-slate-900">
              {warning.action === "final_warning" ? "Final warning" : "Integrity warning"}
            </h2>
            <p className="mt-2 text-sm leading-6 text-slate-600">
              You left the assessment ({warning.violation_count} of {warning.max_violations} violations recorded).
              {warning.action === "final_warning"
                ? " One more violation will submit your assessment automatically and it will not count as a pass."
                : ` You have ${warning.remaining_violations} violation(s) remaining before automatic submission.`}
            </p>
            <button type="button" autoFocus onClick={() => setWarning(null)} className="mt-5 w-full rounded-xl bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white">
              Return to the assessment
            </button>
          </div>
        </div>
      )}

      {pageState === "submitting" && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-white/70">
          <LoaderCircle className="animate-spin text-blue-700" size={32} aria-label="Submitting" />
        </div>
      )}
    </div>
  );
}

function Shell({ children }: { children: ReactNode }) {
  return (
    <main className="flex min-h-screen items-start justify-center bg-slate-50 px-4 py-10 sm:items-center">
      <div className="w-full max-w-2xl rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
        <p className="mb-6 text-sm font-bold text-slate-900">TalentOrbit</p>
        {children}
      </div>
    </main>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl bg-slate-50 p-4">
      <dt className="text-xs font-medium text-slate-500">{label}</dt>
      <dd className="mt-1 font-semibold text-slate-900">{value}</dd>
    </div>
  );
}
