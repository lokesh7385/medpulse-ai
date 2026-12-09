import { useState } from 'react';
import { AlertCircle, ArrowRight, CalendarClock, CheckCircle2, Flame, Tag } from 'lucide-react';
import type { ExpiryAssessment, NetworkSnapshot } from '../types/supply';

interface Props {
  snapshot: NetworkSnapshot;
  onGoToTransfers: () => void;
}

const ACTION_BADGE: Record<
  ExpiryAssessment['action'],
  { label: string; cls: string; Icon: typeof Flame }
> = {
  REDISTRIBUTE_PRIORITY: {
    label: 'REDISTRIBUTE PRIORITY',
    cls: 'border-rose-300 bg-rose-50 text-rose-800',
    Icon: Flame,
  },
  CONSUME_FIRST: {
    label: 'CONSUME FIRST (FEFO)',
    cls: 'border-amber-300 bg-amber-50 text-amber-800',
    Icon: CalendarClock,
  },
  RETURN_OR_DISCOUNT: {
    label: 'RETURN / DISCOUNT',
    cls: 'border-purple-300 bg-purple-50 text-purple-800',
    Icon: Tag,
  },
  HEALTHY: {
    label: 'HEALTHY',
    cls: 'border-emerald-300 bg-emerald-50 text-emerald-800',
    Icon: CheckCircle2,
  },
};

export function ExpiryView({ snapshot, onGoToTransfers }: Props) {
  const [onlyAtRisk, setOnlyAtRisk] = useState(true);
  const facById = new Map(snapshot.facilities.map((f) => [f.id, f]));
  const medById = new Map(snapshot.medicines.map((m) => [m.id, m]));

  const rows = snapshot.expiry_assessments.filter((e) =>
    onlyAtRisk ? e.at_risk_expiring_units >= 1 || e.action !== 'HEALTHY' : true,
  );
  const totalAtRiskVal = snapshot.expiry_assessments.reduce((acc, e) => acc + e.at_risk_value, 0);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-bold text-slate-900">
            <AlertCircle className="h-5 w-5 text-amber-600" aria-hidden="true" />
            FEFO Expiry Radar
          </h2>
          <p className="text-xs text-slate-600">
            Identifies lots whose shelf-life ends before projected local consumption can absorb them. Total unmitigated value at risk:{' '}
            <strong className="text-rose-700">
              ${totalAtRiskVal.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
            </strong>
          </p>
        </div>

        <div role="group" aria-label="Expiry lot filter" className="flex items-center gap-2">
          <button
            type="button"
            aria-pressed={onlyAtRisk}
            onClick={() => setOnlyAtRisk(true)}
            className={`min-h-8 rounded-lg px-3 py-1.5 text-xs font-semibold ${
              onlyAtRisk ? 'bg-slate-900 text-white' : 'border border-slate-300 bg-white text-slate-700'
            }`}
          >
            At-Risk Lots
          </button>
          <button
            type="button"
            aria-pressed={!onlyAtRisk}
            onClick={() => setOnlyAtRisk(false)}
            className={`min-h-8 rounded-lg px-3 py-1.5 text-xs font-semibold ${
              !onlyAtRisk ? 'bg-slate-900 text-white' : 'border border-slate-300 bg-white text-slate-700'
            }`}
          >
            All Lots ({snapshot.expiry_assessments.length})
          </button>
        </div>
      </div>

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xs">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-xs">
            <thead className="bg-slate-50 text-start font-semibold text-slate-700">
              <tr>
                <th className="px-4 py-3">Facility & Medicine</th>
                <th className="px-4 py-3">Lot #</th>
                <th className="px-4 py-3">Qty / Local Absorbed</th>
                <th className="px-4 py-3">Expiry</th>
                <th className="px-4 py-3">At-Risk Waste</th>
                <th className="px-4 py-3">Recommended Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((item) => {
                const fac = facById.get(item.facility_id);
                const med = medById.get(item.medicine_id);
                const badge = ACTION_BADGE[item.action];
                const Icon = badge.Icon;
                return (
                  <tr key={item.batch_id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3">
                      <div className="font-semibold text-slate-900">{fac?.name}</div>
                      <div className="text-slate-600">{med?.name}</div>
                    </td>
                    <td className="px-4 py-3 font-mono font-medium">{item.lot_number}</td>
                    <td className="px-4 py-3">
                      <span className="font-bold text-slate-900">{item.quantity}</span>{' '}
                      <span className="text-slate-600">
                        (local FEFO use: {item.projected_consumed_before_expiry.toFixed(0)})
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-semibold">{item.days_to_expiry}d</div>
                      <div className="text-slate-600">{item.expiry_date}</div>
                    </td>
                    <td className="px-4 py-3">
                      {item.at_risk_expiring_units >= 1 ? (
                        <div>
                          <span className="font-bold text-rose-700">
                            {item.at_risk_expiring_units.toFixed(1)}{' '}
                            {item.at_risk_expiring_units === 1 ? 'unit' : 'units'}
                          </span>
                          <div className="text-slate-600">
                            ${item.at_risk_value.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                          </div>
                        </div>
                      ) : (
                        <span className="text-emerald-700">0 units</span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 font-semibold ${badge.cls}`}
                        >
                          <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                          {badge.label}
                        </span>
                        {item.action === 'REDISTRIBUTE_PRIORITY' && (
                          <button
                            type="button"
                            onClick={onGoToTransfers}
                            className="inline-flex min-h-7 items-center gap-1 rounded-md px-2 py-1 font-semibold text-sky-700 hover:bg-sky-50 hover:underline"
                          >
                            Rescue <ArrowRight className="h-3 w-3 shrink-0" aria-hidden="true" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
              {rows.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-slate-600">
                    No at-risk expiring batches detected under current demand projections.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
