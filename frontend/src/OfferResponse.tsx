import { useEffect, useState } from "react";
import { BadgeCheck, BriefcaseBusiness, CalendarClock, LoaderCircle, MapPin, Wallet, XCircle } from "lucide-react";

import { ApiError, apiRequest, formatDate, formatLabel } from "./lib/api";

type Offer = {
  status: string;
  job_title: string | null;
  candidate_name: string | null;
  employment_type: string | null;
  location: string | null;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string | null;
  salary_period: string | null;
  additional_terms: Record<string, string | number | boolean | null> | null;
  expires_at: string | null;
  responded_at: string | null;
  position_allocated: boolean;
};

function salaryText(offer: Offer): string {
  const { salary_min: low, salary_max: high, salary_currency: currency, salary_period: period } = offer;
  if (low === null && high === null) return "As discussed";
  const fmt = (value: number) => value.toLocaleString();
  const range = low !== null && high !== null && low !== high ? `${fmt(low)} – ${fmt(high)}` : fmt((low ?? high) as number);
  return `${currency ?? ""} ${range} per ${period ?? "year"}`.trim();
}

const STATUS_MESSAGES: Record<string, string> = {
  accepted: "You accepted this offer and your position has been confirmed. Welcome aboard!",
  rejected: "You declined this offer. Thank you for letting us know.",
  expired: "This offer has expired and can no longer be accepted.",
  position_unavailable: "All positions for this role were filled before your acceptance was received.",
  pending_delivery: "This offer is still being prepared.",
};

export default function OfferResponse({ token }: { token: string }) {
  const base = `/api/v1/offers/${encodeURIComponent(token)}`;
  const [offer, setOffer] = useState<Offer | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<"accept" | "reject" | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    apiRequest<Offer>(base)
      .then((data) => {
        if (!cancelled) setOffer(data);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(
            err instanceof ApiError && err.status === 404
              ? "This offer link is invalid. Please use the link from your offer email."
              : err instanceof Error
                ? err.message
                : "Could not load the offer.",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [base]);

  async function respond(action: "accept" | "reject") {
    const question =
      action === "accept"
        ? "Accept this offer? This confirms your position."
        : "Decline this offer? This cannot be undone.";
    if (!window.confirm(question)) return;
    setBusy(action);
    setError("");
    try {
      setOffer(await apiRequest<Offer>(`${base}/${action}`, { method: "POST" }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not record your response.");
      try {
        setOffer(await apiRequest<Offer>(base));
      } catch {
        /* keep the previous view */
      }
    } finally {
      setBusy(null);
    }
  }

  return (
    <main className="flex min-h-screen items-start justify-center bg-slate-50 px-4 py-10 sm:items-center">
      <div className="w-full max-w-2xl rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
        <p className="mb-6 text-sm font-bold text-slate-900">TalentOrbit</p>

        {loading && (
          <div role="status" className="flex items-center justify-center gap-3 py-12 text-slate-600">
            <LoaderCircle className="animate-spin" size={22} aria-hidden="true" /> Loading your offer…
          </div>
        )}

        {!loading && !offer && (
          <div className="py-10 text-center">
            <XCircle className="mx-auto text-slate-400" size={44} aria-hidden="true" />
            <p role="alert" className="mx-auto mt-4 max-w-md text-sm text-slate-600">{error}</p>
          </div>
        )}

        {offer && (
          <>
            <p className="text-sm font-semibold uppercase tracking-wider text-blue-700">Offer of employment</p>
            <h1 className="mt-1 text-2xl font-bold text-slate-900">{offer.job_title}</h1>
            {offer.candidate_name && <p className="mt-1 text-sm text-slate-500">For {offer.candidate_name}</p>}

            <dl className="mt-6 grid gap-3 sm:grid-cols-2">
              <Term icon={BriefcaseBusiness} label="Employment type" value={formatLabel(offer.employment_type)} />
              <Term icon={MapPin} label="Location" value={offer.location || "To be confirmed"} />
              <Term icon={Wallet} label="Compensation" value={salaryText(offer)} />
              <Term icon={CalendarClock} label="Respond by" value={formatDate(offer.expires_at)} />
            </dl>

            {offer.additional_terms && Object.keys(offer.additional_terms).length > 0 && (
              <section className="mt-5 rounded-xl border border-slate-200 p-4">
                <h2 className="text-sm font-semibold text-slate-900">Additional terms</h2>
                <dl className="mt-2 space-y-1 text-sm">
                  {Object.entries(offer.additional_terms).map(([key, value]) => (
                    <div key={key} className="flex flex-wrap gap-2">
                      <dt className="font-medium text-slate-600">{formatLabel(key)}:</dt>
                      <dd className="text-slate-800">{String(value ?? "")}</dd>
                    </div>
                  ))}
                </dl>
              </section>
            )}

            {error && <p role="alert" className="mt-5 rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}

            {offer.status === "sent" ? (
              <div className="mt-6 flex flex-col gap-3 sm:flex-row">
                <button type="button" onClick={() => void respond("accept")} disabled={busy !== null} className="inline-flex flex-1 items-center justify-center gap-2 rounded-xl bg-emerald-600 px-5 py-3 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-60">
                  <BadgeCheck size={17} aria-hidden="true" /> {busy === "accept" ? "Accepting…" : "Accept offer"}
                </button>
                <button type="button" onClick={() => void respond("reject")} disabled={busy !== null} className="flex-1 rounded-xl border border-slate-300 px-5 py-3 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60">
                  {busy === "reject" ? "Declining…" : "Decline offer"}
                </button>
              </div>
            ) : (
              <p role="status" className={`mt-6 rounded-xl p-4 text-sm font-medium ${offer.status === "accepted" ? "bg-emerald-50 text-emerald-800" : "bg-slate-100 text-slate-700"}`}>
                {STATUS_MESSAGES[offer.status] || formatLabel(offer.status)}
              </p>
            )}

            <p className="mt-6 text-xs leading-5 text-slate-500">
              Positions are limited and are confirmed only when an offer is accepted.
            </p>
          </>
        )}
      </div>
    </main>
  );
}

function Term({ icon: Icon, label, value }: { icon: typeof MapPin; label: string; value: string }) {
  return (
    <div className="flex items-start gap-3 rounded-xl bg-slate-50 p-4">
      <Icon size={18} className="mt-0.5 text-slate-500" aria-hidden="true" />
      <div>
        <dt className="text-xs font-medium text-slate-500">{label}</dt>
        <dd className="mt-0.5 text-sm font-semibold text-slate-900">{value}</dd>
      </div>
    </div>
  );
}
