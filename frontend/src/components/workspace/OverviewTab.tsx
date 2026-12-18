import { BadgeCheck, BriefcaseBusiness, ClipboardCheck, FileText, Send, Users } from "lucide-react";

import { formatPercent } from "../../lib/api";
import { Panel, StatCard } from "../ui";
import GmailPanel from "./GmailPanel";
import type { DashboardSummary } from "./types";

type FunnelStage = { label: string; value: number; note: string };

/** Single-series horizontal funnel: one hue, values in text ink, hover tooltip. */
export function RecruitmentFunnel({ stages }: { stages: FunnelStage[] }) {
  const max = Math.max(1, ...stages.map((stage) => stage.value));
  return (
    <figure>
      <div className="space-y-[2px]" aria-hidden="true">
        {stages.map((stage) => (
          <div key={stage.label} className="group relative grid grid-cols-[8.5rem_1fr_3rem] items-center gap-3 py-1.5">
            <span className="truncate text-sm text-slate-600">{stage.label}</span>
            <div className="h-6 rounded-r bg-slate-100">
              <div
                className="h-full rounded-r bg-blue-600 transition-[width] group-hover:bg-blue-700"
                style={{ width: `${stage.value === 0 ? 0 : Math.max(2, (stage.value / max) * 100)}%` }}
              />
            </div>
            <span className="text-right text-sm font-semibold tabular-nums text-slate-900">{stage.value}</span>
            <span className="pointer-events-none absolute left-36 top-full z-10 mt-1 hidden whitespace-nowrap rounded-lg bg-slate-900 px-2.5 py-1.5 text-xs text-white shadow-lg group-hover:block">
              {stage.label}: {stage.value} · {stage.note}
            </span>
          </div>
        ))}
      </div>
      <table className="sr-only">
        <caption>Recruitment funnel</caption>
        <thead>
          <tr><th>Stage</th><th>Count</th><th>Note</th></tr>
        </thead>
        <tbody>
          {stages.map((stage) => (
            <tr key={stage.label}><td>{stage.label}</td><td>{stage.value}</td><td>{stage.note}</td></tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}

type Props = {
  summary: DashboardSummary;
  onConnect: () => void;
  onSync: () => void;
  connecting: boolean;
  syncing: boolean;
};

export default function OverviewTab({ summary, onConnect, onSync, connecting, syncing }: Props) {
  const { conversion } = summary;
  const stages: FunnelStage[] = [
    { label: "Applications", value: summary.applicants.resume_versions, note: `${summary.applicants.unique} unique applicants` },
    { label: "ATS qualified", value: summary.matching.ats_qualified, note: `${formatPercent(conversion.ats_qualification_rate)} of evaluated` },
    { label: "Invited", value: summary.assessments.invited, note: `${summary.assessments.awaiting_delivery} awaiting delivery` },
    { label: "Completed", value: summary.assessments.completed, note: `${formatPercent(conversion.assessment_completion_rate)} of invited` },
    { label: "Passed", value: summary.assessments.passed, note: `${formatPercent(conversion.assessment_pass_rate)} of completed` },
    { label: "Offers", value: summary.offers.total, note: `${summary.offers.pending_response} awaiting response` },
    { label: "Hired", value: summary.offers.accepted, note: `${formatPercent(conversion.offer_acceptance_rate)} acceptance` },
  ];

  return (
    <div className="space-y-6">
      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard label="Active jobs" value={summary.jobs.active} detail={`${summary.jobs.total} total · ${summary.jobs.closed} closed`} icon={BriefcaseBusiness} />
        <StatCard label="Applications" value={summary.applicants.resume_versions} detail={`${summary.applicants.unique} unique · ${summary.applicants.duplicates_ignored} duplicates ignored`} icon={FileText} accent="text-violet-700 bg-violet-50" />
        <StatCard label="ATS qualified" value={summary.matching.ats_qualified} detail={`${summary.matching.completed} evaluated · ${summary.matching.failed} awaiting retry`} icon={Users} accent="text-sky-700 bg-sky-50" />
        <StatCard label="Assessment invitations" value={summary.assessments.invited} detail={`${summary.assessments.in_progress} in progress`} icon={Send} accent="text-indigo-700 bg-indigo-50" />
        <StatCard label="Assessments completed" value={summary.assessments.completed} detail={`${summary.assessments.passed} passed · ${summary.assessments.terminated} terminated`} icon={ClipboardCheck} accent="text-teal-700 bg-teal-50" />
        <StatCard label="Offers pending" value={summary.offers.pending_response + summary.offers.pending_delivery} detail={`${summary.offers.pending_delivery} awaiting email delivery`} icon={Send} accent="text-amber-700 bg-amber-50" />
        <StatCard label="Offers accepted" value={summary.offers.accepted} detail={`${summary.offers.rejected} declined · ${summary.offers.expired} expired`} icon={BadgeCheck} accent="text-emerald-700 bg-emerald-50" />
        <StatCard label="Positions" value={`${summary.positions.allocated}/${summary.positions.total}`} detail={`${summary.positions.available} open positions available`} icon={BriefcaseBusiness} accent="text-slate-700 bg-slate-100" />
      </section>

      <div className="grid gap-6 lg:grid-cols-3">
        <Panel title="Recruitment funnel" description="Every stage is counted from database records." className="lg:col-span-2">
          <RecruitmentFunnel stages={stages} />
          <dl className="mt-5 grid grid-cols-2 gap-3 border-t border-slate-100 pt-4 text-sm sm:grid-cols-4">
            <Rate label="ATS qualification" value={conversion.ats_qualification_rate} />
            <Rate label="Assessment pass" value={conversion.assessment_pass_rate} />
            <Rate label="Offer acceptance" value={conversion.offer_acceptance_rate} />
            <Rate label="Application → hire" value={conversion.application_to_hire_rate} />
          </dl>
        </Panel>
        <GmailPanel gmail={summary.gmail} onConnect={onConnect} onSync={onSync} connecting={connecting} syncing={syncing} />
      </div>
    </div>
  );
}

function Rate({ label, value }: { label: string; value: number | null }) {
  return (
    <div>
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="mt-0.5 font-semibold tabular-nums text-slate-900">{formatPercent(value)}</dd>
    </div>
  );
}
