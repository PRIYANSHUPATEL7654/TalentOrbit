import type { ReactNode } from "react";
import { AlertCircle, CheckCircle2, Inbox, LoaderCircle } from "lucide-react";
import type { LucideIcon } from "lucide-react";

import { formatLabel } from "../lib/api";

type Tone = "neutral" | "info" | "success" | "warning" | "danger" | "violet";

const TONE_CLASSES: Record<Tone, string> = {
  neutral: "bg-slate-100 text-slate-700 ring-slate-200",
  info: "bg-blue-50 text-blue-700 ring-blue-200",
  success: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  warning: "bg-amber-50 text-amber-800 ring-amber-200",
  danger: "bg-red-50 text-red-700 ring-red-200",
  violet: "bg-violet-50 text-violet-700 ring-violet-200",
};

const STATUS_TONES: Record<string, Tone> = {
  active: "success",
  closed: "neutral",
  hired: "success",
  accepted: "success",
  submitted: "info",
  sent: "info",
  completed: "success",
  assessment_passed: "success",
  assessment_invited: "info",
  assessment_started: "violet",
  started: "violet",
  assessment_pending: "warning",
  pending_delivery: "warning",
  offer_pending: "warning",
  offer_sent: "violet",
  created: "warning",
  running: "info",
  completed_with_errors: "warning",
  no_vacancy: "neutral",
  ats_rejected: "neutral",
  rejected: "neutral",
  offer_rejected: "neutral",
  expired: "neutral",
  offer_expired: "neutral",
  assessment_failed: "danger",
  assessment_terminated: "danger",
  terminated: "danger",
  position_unavailable: "danger",
  failed: "danger",
};

export function StatusBadge({ status, label }: { status: string | null | undefined; label?: string }) {
  const tone = STATUS_TONES[status || ""] || "neutral";
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${TONE_CLASSES[tone]}`}
    >
      {label || formatLabel(status)}
    </span>
  );
}

export function StatCard({
  label,
  value,
  detail,
  icon: Icon,
  accent = "text-blue-700 bg-blue-50",
}: {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  icon: LucideIcon;
  accent?: string;
}) {
  return (
    <article className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex items-start justify-between gap-3">
        <p className="text-sm font-medium text-slate-500">{label}</p>
        <span className={`rounded-lg p-2 ${accent}`}>
          <Icon size={18} aria-hidden="true" />
        </span>
      </div>
      <p className="mt-2 text-3xl font-bold tabular-nums tracking-tight text-slate-900">{value}</p>
      {detail && <p className="mt-1 text-xs text-slate-500">{detail}</p>}
    </article>
  );
}

export function Panel({
  title,
  description,
  actions,
  children,
  className = "",
}: {
  title: string;
  description?: string;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-2xl border border-slate-200 bg-white p-5 shadow-sm ${className}`}>
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-start">
        <div>
          <h2 className="font-semibold text-slate-900">{title}</h2>
          {description && <p className="mt-1 text-sm text-slate-500">{description}</p>}
        </div>
        {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
      </div>
      <div className="mt-4">{children}</div>
    </section>
  );
}

export function EmptyState({ title, message }: { title: string; message: string }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-10 text-center">
      <Inbox size={28} className="text-slate-400" aria-hidden="true" />
      <p className="mt-3 text-sm font-semibold text-slate-700">{title}</p>
      <p className="mt-1 max-w-md text-sm text-slate-500">{message}</p>
    </div>
  );
}

export function Alert({ tone, children }: { tone: "error" | "success"; children: ReactNode }) {
  const isError = tone === "error";
  const Icon = isError ? AlertCircle : CheckCircle2;
  return (
    <div
      role={isError ? "alert" : "status"}
      className={`flex items-start gap-3 rounded-xl border p-4 text-sm ${
        isError ? "border-red-200 bg-red-50 text-red-800" : "border-emerald-200 bg-emerald-50 text-emerald-800"
      }`}
    >
      <Icon size={18} className="mt-0.5 shrink-0" aria-hidden="true" />
      <div>{children}</div>
    </div>
  );
}

export function Spinner({ label }: { label: string }) {
  return (
    <div role="status" className="flex min-h-64 items-center justify-center gap-3 text-sm text-slate-500">
      <LoaderCircle className="animate-spin" size={20} aria-hidden="true" />
      {label}
    </div>
  );
}

