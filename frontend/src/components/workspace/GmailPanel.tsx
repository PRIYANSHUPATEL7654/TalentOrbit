import { Mail, RefreshCw, ShieldCheck } from "lucide-react";

import { formatDate } from "../../lib/api";
import { Panel, StatusBadge } from "../ui";
import { buttonStyles } from "../styles";
import type { GmailHealth } from "./types";

type Props = {
  gmail: GmailHealth;
  onConnect: () => void;
  onSync: () => void;
  connecting: boolean;
  syncing: boolean;
};

/** Connection health only - TalentOrbit never shows the mailbox contents. */
export default function GmailPanel({ gmail, onConnect, onSync, connecting, syncing }: Props) {
  return (
    <Panel title="Recruitment mailbox" description="Dedicated Gmail account for applications.">
      <div className="rounded-xl bg-slate-50 p-4">
        <div className="flex items-center justify-between gap-2">
          <span className="flex items-center gap-2 text-sm font-semibold text-slate-800">
            <span className={`h-2.5 w-2.5 rounded-full ${gmail.connected ? "bg-emerald-500" : "bg-red-500"}`} aria-hidden="true" />
            {gmail.connected ? "Connected" : "Not connected"}
          </span>
          {gmail.last_sync_status && <StatusBadge status={gmail.last_sync_status} />}
        </div>
        <p className="mt-2 break-all text-sm text-slate-600">{gmail.gmail_address || "No mailbox connected yet."}</p>
        {gmail.connected && (
          <dl className="mt-3 space-y-1 text-xs text-slate-500">
            <div className="flex justify-between gap-2"><dt>Applications accepted since</dt><dd>{formatDate(gmail.activation_cutoff)}</dd></div>
            <div className="flex justify-between gap-2"><dt>Last successful sync</dt><dd>{formatDate(gmail.last_sync_completed_at)}</dd></div>
            <div className="flex justify-between gap-2"><dt>Messages tracked</dt><dd>{gmail.messages}</dd></div>
            <div className="flex justify-between gap-2"><dt>Awaiting retry</dt><dd>{gmail.messages_failed + gmail.messages_pending}</dd></div>
          </dl>
        )}
        {gmail.connected && !gmail.can_send && (
          <p className="mt-3 rounded-lg bg-amber-50 p-2 text-xs text-amber-800">
            Send permission is missing. Reconnect Gmail so invitations and offers can be emailed.
          </p>
        )}
        {gmail.last_sync_status === "failed" && gmail.last_sync_error && (
          <p role="alert" className="mt-3 rounded-lg bg-red-50 p-2 text-xs text-red-700">{gmail.last_sync_error}</p>
        )}
      </div>

      <div className="mt-4 space-y-2">
        {gmail.connected && (
          <button type="button" onClick={onSync} disabled={syncing} className={`${buttonStyles.primary} w-full`}>
            <RefreshCw size={16} className={syncing ? "animate-spin" : ""} aria-hidden="true" />
            {syncing ? "Synchronizing…" : "Sync applications now"}
          </button>
        )}
        <button type="button" onClick={onConnect} disabled={connecting} className={`${gmail.connected ? buttonStyles.secondary : buttonStyles.primary} w-full`}>
          <Mail size={16} aria-hidden="true" />
          {connecting ? "Redirecting to Google…" : gmail.connected ? "Reconnect Gmail" : "Connect Gmail"}
        </button>
        <p className="flex items-start gap-1.5 text-xs leading-5 text-slate-500">
          <ShieldCheck size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
          Only new emails with resumes are processed. Inbox contents are never displayed.
        </p>
      </div>
    </Panel>
  );
}
