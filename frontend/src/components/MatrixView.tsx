import { ArrowRight, BrainCircuit, DollarSign, PackageCheck, ShieldAlert, Snowflake } from 'lucide-react';
import type { Facility, ForecastSummary, Medicine, NetworkSnapshot } from '../types/supply';
import { RealDataPanel } from './RealDataPanel';
import { RiskBadge } from './RiskBadge';

interface Props {
  snapshot: NetworkSnapshot;
  canEditReal?: boolean;
  onSelectCell: (facility: Facility, medicine: Medicine) => void;
  onGoToTransfers: () => void;
  onDataMutated?: (msg: string) => void;
  onError?: (msg: string) => void;
}

export function MatrixView({
  snapshot,
  canEditReal = false,
  onSelectCell,
  onGoToTransfers,
  onDataMutated,
  onError,
}: Props) {
  const fcMap = new Map<string, ForecastSummary>();
  for (const fc of snapshot.forecasts) {
    fcMap.set(`${fc.facility_id}-${fc.medicine_id}`, fc);
  }

  const execSummary = snapshot.explanations.find((x) => x.scope === 'NETWORK_SUMMARY');
  const stockoutAlerts = snapshot.explanations.filter((x) => x.scope === 'STOCKOUT_ALERT');

  if (snapshot.workspace === 'real' && snapshot.facilities.length === 0) {
    return (
      <div className="space-y-4">
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-950">
          <strong>Real Data Workspace Active:</strong> No demo records are loaded here. Upload your own hospital inventory & consumption CSVs (or add facilities/medicines manually) to compute live FEFO forecasts and MILP redistribution plans.
        </div>
        <RealDataPanel
          facilities={snapshot.facilities}
          medicines={snapshot.medicines}
          canEdit={canEditReal}
          onDataMutated={onDataMutated ?? (() => {})}
          onError={onError ?? (() => {})}
        />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* KPI Strip */}
      <section aria-label="Key performance indicators" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-rose-200 bg-white p-4 shadow-xs">
          <div className="flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-rose-700">
            <span>Critical / High Risks</span>
            <ShieldAlert className="h-4 w-4" aria-hidden="true" />
          </div>
          <div className="mt-2 tabular-nums text-2xl font-bold text-slate-900">
            {snapshot.kpis.critical_shortages}{' '}
            <span className="text-sm font-medium text-slate-600">
              critical / {snapshot.kpis.high_risk_shortages} high
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-600">FEFO-coupled stockout horizon</p>
        </div>

        <div className="rounded-xl border border-sky-200 bg-white p-4 shadow-xs">
          <div className="flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-sky-700">
            <span>MILP Transfers Queued</span>
            <PackageCheck className="h-4 w-4 shrink-0" aria-hidden="true" />
          </div>
          <div className="mt-2 tabular-nums text-2xl font-bold text-slate-900">
            {snapshot.kpis.recommended_transfers}
          </div>
          <button
            type="button"
            onClick={onGoToTransfers}
            className="mt-1 inline-flex min-h-7 items-center gap-1 rounded px-0.5 py-1 text-xs font-semibold text-sky-700 hover:underline"
          >
            Review transfer queue <ArrowRight className="h-3 w-3 shrink-0" aria-hidden="true" />
          </button>
        </div>

        <div className="rounded-xl border border-emerald-200 bg-white p-4 shadow-xs">
          <div className="flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-emerald-700">
            <span>Expiry Waste Rescued</span>
            <DollarSign className="h-4 w-4 shrink-0" aria-hidden="true" />
          </div>
          <div className="mt-2 tabular-nums text-2xl font-bold text-slate-900">
            ${snapshot.kpis.expiring_value_rescued.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
          </div>
          <p className="mt-1 tabular-nums text-xs text-slate-600">
            {snapshot.kpis.expiring_units_rescued} units diverted before expiry
          </p>
        </div>

        <div className="rounded-xl border border-indigo-200 bg-white p-4 shadow-xs">
          <div className="flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-indigo-700">
            <span>Procurement Saved</span>
            <BrainCircuit className="h-4 w-4 shrink-0" aria-hidden="true" />
          </div>
          <div className="mt-2 tabular-nums text-2xl font-bold text-slate-900">
            ${snapshot.kpis.procurement_savings.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
          </div>
          <p className="mt-1 tabular-nums text-xs text-slate-600">
            Solved in {snapshot.kpis.solve_time_ms.toFixed(1)} ms
          </p>
        </div>
      </section>

      {/* Executive Causal Intelligence Banner */}
      {execSummary && (
        <section
          aria-label="AI Decision Intelligence Summary"
          className="rounded-xl border border-sky-200 bg-gradient-to-r from-sky-50 to-white p-4 shadow-xs"
        >
          <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
            <div className="min-w-0 space-y-1">
              <div className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-sky-800">
                <BrainCircuit className="h-4 w-4 shrink-0" aria-hidden="true" />
                AI Decision Intelligence
              </div>
              <h2 className="text-base font-bold text-slate-900">{execSummary.headline}</h2>
              <p className="text-sm text-slate-700">{execSummary.why_happening}</p>
            </div>
            <div className="shrink-0 rounded-lg border border-sky-200 bg-white px-3 py-2 text-xs text-slate-700 tabular-nums">
              <div className="font-semibold text-sky-900">Quantified Impact</div>
              <div>{execSummary.quantified_impact}</div>
            </div>
          </div>
        </section>
      )}

      {/* Facility x Medicine Inventory Matrix */}
      <section className="rounded-xl border border-slate-200 bg-white shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-3.5">
          <div className="min-w-0">
            <h2 className="text-base font-bold text-slate-900">
              Network Inventory & Stockout Matrix
            </h2>
            <p className="text-xs text-slate-600">
              Click any facility-medicine cell to inspect 30-day FEFO forecast curves &amp; lot expiry breakdown.
            </p>
          </div>
          <div className="text-xs text-slate-600">
            Anchor Date: <span className="font-mono font-medium">{snapshot.reference_date}</span>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-start text-xs font-semibold text-slate-700">
              <tr>
                <th className="sticky start-0 z-10 bg-slate-50 px-4 py-3">Medicine</th>
                {snapshot.facilities.map((fac) => (
                  <th key={fac.id} className="min-w-[155px] px-3 py-3">
                    <div className="font-bold text-slate-900">{fac.code}</div>
                    <div className="truncate text-[11px] font-normal text-slate-600" title={fac.name}>
                      {fac.name}
                    </div>
                    {!fac.has_cold_chain && (
                      <span className="text-[10px] font-medium text-amber-800">No Cold-Chain</span>
                    )}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {snapshot.medicines.map((med) => (
                <tr key={med.id} className="hover:bg-slate-50/60">
                  <td className="sticky start-0 z-10 bg-white px-4 py-3 align-top">
                    <div className="flex items-center gap-1.5 font-semibold text-slate-900">
                      <span>{med.name}</span>
                      {med.requires_cold_chain && (
                        <Snowflake className="h-3.5 w-3.5 shrink-0 text-cyan-700" aria-label="Requires cold chain" />
                      )}
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-slate-600">
                      <span className="whitespace-nowrap font-mono">{med.code}</span>
                      <span>• {med.criticality_tier}</span>
                      <span className="whitespace-nowrap">• ${med.unit_cost.toFixed(2)}/unit</span>
                    </div>
                  </td>

                  {snapshot.facilities.map((fac) => {
                    const fc = fcMap.get(`${fac.id}-${med.id}`);
                    if (!fc || (med.requires_cold_chain && !fac.has_cold_chain && fc.total_on_hand === 0)) {
                      return (
                        <td key={fac.id} className="px-3 py-3 text-xs text-slate-600">
                          N/A (No cold-chain)
                        </td>
                      );
                    }
                    return (
                      <td key={fac.id} className="px-3 py-2.5 align-top">
                        <button
                          type="button"
                          onClick={() => onSelectCell(fac, med)}
                          className="w-full rounded-lg border border-slate-200 bg-slate-50/70 p-2 text-start transition hover:border-sky-400 hover:bg-sky-50/60"
                          aria-label={`Inspect ${fac.name} ${med.name}, ${fc.total_on_hand} units, ${fc.risk_level}`}
                        >
                          <div className="flex items-baseline justify-between gap-1">
                            <span className="tabular-nums text-base font-bold text-slate-900">
                              {fc.total_on_hand}
                            </span>
                            <span className="text-[11px] text-slate-600">{med.unit_label}</span>
                          </div>
                          <div className="mt-1 flex items-center justify-between gap-1">
                            <RiskBadge risk={fc.risk_level} compact />
                            <span className="tabular-nums text-[11px] font-medium text-slate-700">
                              {fc.days_until_stockout >= 365 ? '365+d' : `${fc.days_until_stockout.toFixed(1)}d`}
                            </span>
                          </div>
                        </button>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Causal Risk Breakdowns */}
      {stockoutAlerts.length > 0 && (
        <section aria-label="Critical stockout causal alerts" className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {stockoutAlerts.map((alert) => (
            <article key={alert.entity_key} className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
              <h3 className="text-sm font-bold text-slate-900">{alert.headline}</h3>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-700">{alert.why_happening}</p>
              <div className="mt-2.5 rounded-lg bg-slate-50 p-2.5 text-xs text-slate-800">
                <span className="font-semibold text-sky-800">Action: </span>
                {alert.recommended_actions[0]}
              </div>
            </article>
          ))}
        </section>
      )}
    </div>
  );
}
