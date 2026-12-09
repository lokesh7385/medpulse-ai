import { useState } from 'react';
import { ArrowRight, CheckCircle2, Clock, Send, ShoppingCart, Truck, XCircle } from 'lucide-react';
import { api } from '../api/client';
import type {
  NetworkSnapshot,
  ProcurementRecommendation,
  TransferProposalRecord,
  TransferRecommendation,
  UserProfile,
} from '../types/supply';
import { RiskBadge } from './RiskBadge';

interface Props {
  snapshot: NetworkSnapshot;
  proposals: TransferProposalRecord[];
  user: UserProfile;
  onMutated: (msg: string) => void;
  onError: (msg: string) => void;
}

export function RedistributionView({ snapshot, proposals, user, onMutated, onError }: Props) {
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const facById = new Map(snapshot.facilities.map((f) => [f.id, f]));
  const medById = new Map(snapshot.medicines.map((m) => [m.id, m]));

  const canApproveAll = user.role === 'ADMIN' || user.role === 'SUPPLY_COORDINATOR';
  const canPropose = (srcFacId: number) =>
    canApproveAll || (user.role === 'PHARMACIST' && user.facility_id === srcFacId);

  async function handleApproveRec(rec: TransferRecommendation) {
    const key = `${rec.batch_id}-${rec.target_facility_id}`;
    setBusyKey(key);
    try {
      await api.approveRecommendation(rec);
      onMutated(`Executed transfer of ${rec.quantity} units (Lot ${rec.lot_number}).`);
    } catch (err: unknown) {
      onError(err instanceof Error ? err.message : 'Transfer execution failed');
    } finally {
      setBusyKey(null);
    }
  }

  async function handleProposeRec(rec: TransferRecommendation) {
    const key = `prop-${rec.batch_id}-${rec.target_facility_id}`;
    setBusyKey(key);
    try {
      await api.proposeTransfer(rec);
      onMutated(`Submitted transfer proposal for ${rec.quantity} units (Lot ${rec.lot_number}).`);
    } catch (err: unknown) {
      onError(err instanceof Error ? err.message : 'Proposal failed');
    } finally {
      setBusyKey(null);
    }
  }

  async function handleProposalAction(id: number, action: 'approve' | 'reject') {
    setBusyKey(`row-${id}`);
    try {
      if (action === 'approve') {
        await api.approveTransfer(id);
        onMutated(`Approved and executed transfer #${id}.`);
      } else {
        await api.rejectTransfer(id, 'Rejected by supply coordinator review');
        onMutated(`Rejected transfer proposal #${id}.`);
      }
    } catch (err: unknown) {
      onError(err instanceof Error ? err.message : 'Action failed');
    } finally {
      setBusyKey(null);
    }
  }

  async function handleApproveProcurement(proc: ProcurementRecommendation) {
    const key = `proc-${proc.facility_id}-${proc.medicine_id}`;
    setBusyKey(key);
    try {
      await api.approveProcurement(proc);
      onMutated(`Approved purchase order (${proc.recommended_order_qty} units).`);
    } catch (err: unknown) {
      onError(err instanceof Error ? err.message : 'Procurement approval failed');
    } finally {
      setBusyKey(null);
    }
  }

  return (
    <div className="space-y-6">
      {/* MILP Transfer Recommendations */}
      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-900">
              <Truck className="h-5 w-5 text-sky-700" aria-hidden="true" />
              MILP-Optimized Redistribution Queue ({snapshot.transfers.length})
            </h2>
            <p className="text-xs text-slate-600">
              Integer MILP guarantees donor safety floors, FEFO absorption caps, cold-chain rules, and zero micro-transfers.
            </p>
          </div>
          {!canApproveAll && (
            <span id="viewer-rbac-note" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs font-medium text-amber-900">
              Signed in as {user.role}: switch to Coordinator or Admin to execute approvals or purchase orders.
            </span>
          )}
        </div>

        {snapshot.transfers.length === 0 ? (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-6 text-center text-sm text-emerald-900">
            All facilities are currently balanced within safety &amp; transit constraints. No transfers needed!
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {snapshot.transfers.map((rec) => {
              const src = facById.get(rec.source_facility_id);
              const dst = facById.get(rec.target_facility_id);
              const med = medById.get(rec.medicine_id);
              const key = `${rec.batch_id}-${rec.target_facility_id}`;
              return (
                <article
                  key={key}
                  className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-4 shadow-xs"
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <span className="inline-block rounded bg-sky-50 px-2 py-0.5 tabular-nums text-xs font-bold text-sky-800">
                          Priority {rec.priority_score}
                        </span>
                        <h3 className="mt-1.5 text-base font-bold text-slate-900">
                          {med?.name} — {rec.quantity} {med?.unit_label}
                        </h3>
                      </div>
                      {rec.expiry_units_saved > 0 && (
                        <span className="shrink-0 rounded-full border border-emerald-300 bg-emerald-50 px-2.5 py-0.5 tabular-nums text-xs font-semibold text-emerald-800">
                          Rescues {rec.expiry_units_saved} expiring (${rec.expiry_value_saved.toFixed(0)})
                        </span>
                      )}
                    </div>

                    <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 px-3 py-2 text-xs">
                      <span className="font-semibold text-slate-900">{src?.name}</span>
                      <ArrowRight className="h-3.5 w-3.5 shrink-0 text-slate-600" aria-hidden="true" />
                      <span className="font-semibold text-sky-800">{dst?.name}</span>
                      <span className="ms-auto font-mono text-slate-600">
                        Lot {rec.lot_number} • {rec.distance_km} km ({rec.transit_days}d)
                      </span>
                    </div>

                    {/* Before / After Coverage Comparison */}
                    <div className="mt-3 grid grid-cols-2 gap-3 text-xs tabular-nums">
                      <div className="rounded-lg border border-slate-200 p-2">
                        <div className="text-slate-600">Recipient Coverage</div>
                        <div className="mt-0.5 font-bold text-slate-900">
                          {rec.target_coverage_before.toFixed(1)}d →{' '}
                          <span className="text-emerald-700">{rec.target_coverage_after.toFixed(1)}d</span>
                        </div>
                      </div>
                      <div className="rounded-lg border border-slate-200 p-2">
                        <div className="text-slate-600">Donor Safety Check</div>
                        <div className="mt-0.5 font-bold text-slate-900">
                          {rec.donor_coverage_before.toFixed(1)}d →{' '}
                          <span className="text-sky-700">{rec.donor_coverage_after.toFixed(1)}d</span>
                        </div>
                      </div>
                    </div>

                    <p className="mt-2.5 text-xs leading-relaxed text-slate-700">{rec.rationale}</p>
                  </div>

                  <div className="mt-4 flex flex-wrap items-center justify-end gap-2 border-t border-slate-100 pt-3">
                    {canPropose(rec.source_facility_id) && !canApproveAll && (
                      <button
                        type="button"
                        disabled={busyKey !== null}
                        onClick={() => handleProposeRec(rec)}
                        className="inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-sky-300 bg-sky-50 px-3 py-1.5 text-xs font-semibold text-sky-900 hover:bg-sky-100 disabled:opacity-50"
                      >
                        <Send className="h-3.5 w-3.5 shrink-0" aria-hidden="true" /> Propose Transfer
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={!canApproveAll || busyKey !== null}
                      aria-describedby={!canApproveAll ? 'viewer-rbac-note' : undefined}
                      onClick={() => handleApproveRec(rec)}
                      className="inline-flex min-h-8 items-center gap-1.5 rounded-lg bg-sky-700 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-800 disabled:cursor-not-allowed disabled:opacity-45"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      {busyKey === key ? 'Executing...' : 'Approve & Execute'}
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      {/* Pending / Executed Transfer Lifecycle Table */}
      {proposals.length > 0 && (
        <section className="rounded-xl border border-slate-200 bg-white shadow-xs">
          <div className="border-b border-slate-200 px-5 py-3">
            <h3 className="text-sm font-bold text-slate-900">
              Transfer Proposals & Execution History ({proposals.length})
            </h3>
          </div>
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-xs">
              <thead className="bg-slate-50 text-start font-semibold text-slate-700">
                <tr>
                  <th className="px-4 py-2.5">Route</th>
                  <th className="px-4 py-2.5">Medicine & Lot</th>
                  <th className="px-4 py-2.5">Qty</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5">By</th>
                  <th className="px-4 py-2.5 text-end">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {proposals.map((p) => (
                  <tr key={p.id}>
                    <td className="px-4 py-2.5 font-medium text-slate-900">
                      {facById.get(p.source_facility_id)?.code} → {facById.get(p.target_facility_id)?.code}
                    </td>
                    <td className="px-4 py-2.5">
                      {medById.get(p.medicine_id)?.code} (<span className="font-mono">{p.lot_number}</span>)
                    </td>
                    <td className="px-4 py-2.5 font-semibold">{p.quantity}</td>
                    <td className="px-4 py-2.5">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-semibold ${
                          p.status === 'COMPLETED'
                            ? 'bg-emerald-50 text-emerald-800'
                            : p.status === 'REJECTED'
                              ? 'bg-rose-50 text-rose-800'
                              : 'bg-amber-50 text-amber-800'
                        }`}
                      >
                        <Clock className="h-3 w-3 shrink-0" aria-hidden="true" />
                        {p.status}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 text-slate-600">{p.reviewed_by ?? p.created_by}</td>
                    <td className="px-4 py-2.5 text-end">
                      {p.status === 'PROPOSED' && canApproveAll ? (
                        <div className="inline-flex gap-1.5">
                          <button
                            type="button"
                            disabled={busyKey !== null}
                            onClick={() => handleProposalAction(p.id, 'approve')}
                            className="min-h-7 rounded bg-emerald-700 px-2.5 py-1 font-semibold text-white hover:bg-emerald-800"
                          >
                            Approve
                          </button>
                          <button
                            type="button"
                            disabled={busyKey !== null}
                            onClick={() => handleProposalAction(p.id, 'reject')}
                            className="inline-flex min-h-7 items-center gap-1 rounded border border-rose-300 px-2 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                          >
                            <XCircle className="h-3 w-3 shrink-0" aria-hidden="true" /> Reject
                          </button>
                        </div>
                      ) : (
                        <span className="text-slate-600">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Net-of-Redistribution Procurement Plan */}
      <section className="rounded-xl border border-slate-200 bg-white shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-3.5">
          <div className="min-w-0">
            <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
              <ShoppingCart className="h-4 w-4 shrink-0 text-indigo-700" aria-hidden="true" />
              Net Procurement Plan (After Redistribution Offset)
            </h2>
            <p className="text-xs text-slate-600">
              Purchase orders rounded to supplier MOQ only for deficits not resolved by inter-facility transfers.
            </p>
          </div>
          <div className="rounded-lg bg-emerald-50 px-3 py-1 tabular-nums text-xs font-bold text-emerald-800">
            Total Saved: ${snapshot.kpis.procurement_savings.toLocaleString()}
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-xs">
            <thead className="bg-slate-50 text-start font-semibold text-slate-700">
              <tr>
                <th className="px-4 py-2.5">Facility</th>
                <th className="px-4 py-2.5">Medicine</th>
                <th className="px-4 py-2.5">Net Stock / ROP</th>
                <th className="px-4 py-2.5">Gross → Offset → Order</th>
                <th className="px-4 py-2.5">Est. Cost (Saved)</th>
                <th className="px-4 py-2.5">Urgency</th>
                <th className="px-4 py-2.5 text-end">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {snapshot.procurements.map((pr) => {
                const fac = facById.get(pr.facility_id);
                const med = medById.get(pr.medicine_id);
                const pKey = `proc-${pr.facility_id}-${pr.medicine_id}`;
                return (
                  <tr key={pKey}>
                    <td className="px-4 py-3 font-medium text-slate-900">{fac?.name}</td>
                    <td className="px-4 py-3">{med?.name}</td>
                    <td className="px-4 py-3 font-mono">
                      {pr.net_post_redistribution_stock} / {pr.reorder_point.toFixed(0)}
                    </td>
                    <td className="px-4 py-3">
                      <span className="text-slate-600">{pr.gross_order_qty}</span> −{' '}
                      <span className="font-semibold text-emerald-700">{pr.redistribution_offset_qty}</span> →{' '}
                      <span className="font-bold text-slate-900">{pr.recommended_order_qty}</span>
                    </td>
                    <td className="px-4 py-3">
                      <span className="font-bold text-slate-900">${pr.estimated_cost.toLocaleString()}</span>
                      {pr.cost_saved_via_redistribution > 0 && (
                        <span className="ms-1.5 text-emerald-700">
                          (saved ${pr.cost_saved_via_redistribution.toLocaleString()})
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <RiskBadge risk={pr.urgency} compact />
                    </td>
                    <td className="px-4 py-3 text-end">
                      {pr.recommended_order_qty > 0 ? (
                        <button
                          type="button"
                          disabled={!canApproveAll || busyKey !== null}
                          aria-describedby={!canApproveAll ? 'viewer-rbac-note' : undefined}
                          onClick={() => handleApproveProcurement(pr)}
                          className="min-h-8 rounded-lg bg-indigo-700 px-3 py-1 font-semibold text-white hover:bg-indigo-800 disabled:cursor-not-allowed disabled:opacity-45"
                        >
                          {busyKey === pKey ? 'Ordering...' : 'Order PO'}
                        </button>
                      ) : (
                        <span className="font-semibold text-emerald-700">Deferred</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
