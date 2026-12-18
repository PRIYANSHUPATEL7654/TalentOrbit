import { useEffect, useState } from "react";
import type { User as FirebaseUser } from "firebase/auth";

import { apiRequest, formatDate } from "../../lib/api";
import { Alert, EmptyState, Panel, Spinner, StatusBadge } from "../ui";
import type { OfferRow } from "./types";

export default function OffersTab({ user, refreshKey }: { user: FirebaseUser; refreshKey: number }) {
  const [offers, setOffers] = useState<OfferRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    apiRequest<OfferRow[]>("/api/v1/offers", { user })
      .then((data) => !cancelled && setOffers(data))
      .catch((err) => !cancelled && setError(err instanceof Error ? err.message : "Could not load offers."));
    return () => {
      cancelled = true;
    };
  }, [user, refreshKey]);

  return (
    <Panel title="Offers" description="Generated automatically after a passed assessment. A position is allocated only when the candidate accepts.">
      {error && <Alert tone="error">{error}</Alert>}
      {!offers && !error && <Spinner label="Loading offers…" />}
      {offers && offers.length === 0 && (
        <EmptyState title="No offers yet" message="Offers appear here when candidates pass their assessment." />
      )}
      {offers && offers.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px] text-left text-sm">
            <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th scope="col" className="py-2 pr-3">Candidate</th>
                <th scope="col" className="py-2 pr-3">Job</th>
                <th scope="col" className="py-2 pr-3">Status</th>
                <th scope="col" className="py-2 pr-3">Sent</th>
                <th scope="col" className="py-2 pr-3">Expires</th>
                <th scope="col" className="py-2">Position</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {offers.map((offer) => (
                <tr key={offer.id} className="align-top">
                  <td className="py-3 pr-3">
                    <p className="font-medium text-slate-900">{offer.candidate_name}</p>
                    <p className="text-xs text-slate-500">{offer.candidate_email}</p>
                  </td>
                  <td className="py-3 pr-3 text-slate-700">{offer.job_title}</td>
                  <td className="py-3 pr-3">
                    <StatusBadge status={offer.status} />
                    {offer.status === "pending_delivery" && (
                      <p className="mt-1 text-xs text-amber-700">
                        {offer.delivery_attempts} delivery attempt(s); retried on next sync
                      </p>
                    )}
                  </td>
                  <td className="py-3 pr-3 text-xs text-slate-500">{formatDate(offer.sent_at)}</td>
                  <td className="py-3 pr-3 text-xs text-slate-500">{formatDate(offer.expires_at)}</td>
                  <td className="py-3 text-xs">{offer.position_allocated ? <StatusBadge status="hired" label="Allocated" /> : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
