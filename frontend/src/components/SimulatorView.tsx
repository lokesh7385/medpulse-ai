import { useEffect, useState } from 'react';
import { RotateCcw, Sliders } from 'lucide-react';
import { api } from '../api/client';
import type { NetworkSnapshot, SimulationQuery } from '../types/supply';

interface Props {
  baseline: NetworkSnapshot;
  sim: SimulationQuery;
  onChangeSim: (next: SimulationQuery) => void;
}

export function SimulatorView({ baseline, sim, onChangeSim }: Props) {
  const [draft, setDraft] = useState<SimulationQuery>(sim);
  const [simulated, setSimulated] = useState<NetworkSnapshot | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Debounce 250ms & abort stale in-flight requests
  useEffect(() => {
    const ctrl = new AbortController();
    const timer = window.setTimeout(() => {
      onChangeSim(draft);
      setLoading(true);
      setError(null);
      api
        .snapshot(draft, ctrl.signal)
        .then((next) => {
          if (!ctrl.signal.aborted) setSimulated(next);
        })
        .catch((err: unknown) => {
          if (ctrl.signal.aborted || (err instanceof Error && err.name === 'AbortError')) return;
          setSimulated(null);
          setError(err instanceof Error ? err.message : 'Simulation failed');
        })
        .finally(() => {
          if (!ctrl.signal.aborted) setLoading(false);
        });
    }, 250);

    return () => {
      window.clearTimeout(timer);
      ctrl.abort();
    };
  }, [draft, onChangeSim]);

  const current = simulated ?? baseline;
  const deltaCrit = current.kpis.critical_shortages - baseline.kpis.critical_shortages;
  const deltaTransfers = current.kpis.recommended_transfers - baseline.kpis.recommended_transfers;
  const deltaProc = current.kpis.total_net_procurement_cost - baseline.kpis.total_net_procurement_cost;
  const deltaRescued = current.kpis.expiring_value_rescued - baseline.kpis.expiring_value_rescued;

  const facById = new Map(current.facilities.map((f) => [f.id, f]));
  const medById = new Map(current.medicines.map((m) => [m.id, m]));

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-4">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-900">
              <Sliders className="h-5 w-5 text-sky-700" aria-hidden="true" />
              What-If Crisis & Supply Shock Simulator
            </h2>
            <p className="text-xs text-slate-600">
              Stress-test outbreak surges, supplier delays, and transport caps in real time without mutating live inventory.
            </p>
          </div>
          <button
            type="button"
            onClick={() =>
              setDraft({ demand_multiplier: 1.0, lead_time_delta_days: 0, max_transit_distance_km: 250 })
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" /> Reset Baseline
          </button>
        </div>

        <div className="mt-5 grid grid-cols-1 gap-6 md:grid-cols-3">
          <div>
            <label htmlFor="sim-demand" className="flex justify-between text-xs font-semibold text-slate-800">
              <span>Demand Surge Multiplier</span>
              <span className="font-mono text-sky-800">{draft.demand_multiplier.toFixed(2)}x</span>
            </label>
            <input
              id="sim-demand"
              type="range"
              min={0.5}
              max={2.5}
              step={0.05}
              value={draft.demand_multiplier}
              onChange={(e) => setDraft({ ...draft, demand_multiplier: Number(e.target.value) })}
              className="mt-1 w-full min-h-6 cursor-pointer py-1 accent-sky-700"
            />
            <div className="relative mt-1 h-4 text-[11px] text-slate-600">
              <span className="absolute left-0">0.5x</span>
              <span className="absolute left-[25%] -translate-x-1/2 font-medium text-slate-700">1.0x (Base)</span>
              <span className="absolute right-0">2.5x</span>
            </div>
          </div>

          <div>
            <label htmlFor="sim-lead" className="flex justify-between text-xs font-semibold text-slate-800">
              <span>Supplier Lead-Time Shift</span>
              <span className="font-mono text-sky-800">
                {draft.lead_time_delta_days >= 0 ? `+${draft.lead_time_delta_days}d` : `${draft.lead_time_delta_days}d`}
              </span>
            </label>
            <input
              id="sim-lead"
              type="range"
              min={-2}
              max={10}
              step={1}
              value={draft.lead_time_delta_days}
              onChange={(e) => setDraft({ ...draft, lead_time_delta_days: Number(e.target.value) })}
              className="mt-1 w-full min-h-6 cursor-pointer py-1 accent-sky-700"
            />
            <div className="relative mt-1 h-4 text-[11px] text-slate-600">
              <span className="absolute left-0">-2d</span>
              <span className="absolute left-[16.7%] -translate-x-1/2 font-medium text-slate-700">0d</span>
              <span className="absolute right-0">+10d</span>
            </div>
          </div>

          <div>
            <label htmlFor="sim-dist" className="flex justify-between text-xs font-semibold text-slate-800">
              <span>Max Transit Distance</span>
              <span className="font-mono text-sky-800">{draft.max_transit_distance_km} km</span>
            </label>
            <input
              id="sim-dist"
              type="range"
              min={25}
              max={500}
              step={25}
              value={draft.max_transit_distance_km}
              onChange={(e) => setDraft({ ...draft, max_transit_distance_km: Number(e.target.value) })}
              className="mt-1 w-full min-h-6 cursor-pointer py-1 accent-sky-700"
            />
            <div className="relative mt-1 h-4 text-[11px] text-slate-600">
              <span className="absolute left-0">25 km</span>
              <span className="absolute left-[47.4%] -translate-x-1/2 font-medium text-slate-700">250 km</span>
              <span className="absolute right-0">500 km</span>
            </div>
          </div>
        </div>
      </section>

      {error && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
          Simulation failed: {error}. Showing baseline data, not simulated results.
        </div>
      )}

      {/* Baseline vs Simulated Delta KPIs */}
      <section aria-label="Simulation comparison KPIs" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs text-slate-600">Simulated Critical Shortages</div>
          <div className="mt-1 flex items-baseline gap-2 tabular-nums">
            <span className="text-2xl font-bold text-slate-900">{current.kpis.critical_shortages}</span>
            <span className={`text-xs font-semibold ${deltaCrit > 0 ? 'text-rose-700' : 'text-emerald-700'}`}>
              ({deltaCrit >= 0 ? `+${deltaCrit}` : deltaCrit} vs base)
            </span>
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs text-slate-600">MILP Transfers Needed</div>
          <div className="mt-1 flex items-baseline gap-2 tabular-nums">
            <span className="text-2xl font-bold text-slate-900">{current.kpis.recommended_transfers}</span>
            <span className="text-xs font-semibold text-sky-700">
              ({deltaTransfers >= 0 ? `+${deltaTransfers}` : deltaTransfers})
            </span>
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs text-slate-600">Expiry Value Rescued</div>
          <div className="mt-1 flex items-baseline gap-2 tabular-nums">
            <span className="text-2xl font-bold text-slate-900">
              ${current.kpis.expiring_value_rescued.toLocaleString()}
            </span>
            <span className="text-xs font-semibold text-emerald-700">
              ({deltaRescued >= 0 ? `+$${deltaRescued.toFixed(0)}` : `-$${Math.abs(deltaRescued).toFixed(0)}`})
            </span>
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs text-slate-600">Net Procurement Spend</div>
          <div className="mt-1 flex items-baseline gap-2 tabular-nums">
            <span className="text-2xl font-bold text-slate-900">
              ${current.kpis.total_net_procurement_cost.toLocaleString()}
            </span>
            <span className={`text-xs font-semibold ${deltaProc > 0 ? 'text-amber-800' : 'text-emerald-700'}`}>
              ({deltaProc >= 0 ? `+$${deltaProc.toFixed(0)}` : `-$${Math.abs(deltaProc).toFixed(0)}`})
            </span>
          </div>
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-bold text-slate-900">
            Simulated Redistribution Plan ({current.transfers.length} moves)
          </h3>
          <span role="status" aria-live="polite" className="tabular-nums text-xs text-slate-600">
            {loading
              ? 'Re-solving MILP...'
              : error
                ? 'Baseline data — simulation unavailable'
                : `Solved in ${current.kpis.solve_time_ms.toFixed(1)} ms`}
          </span>
        </div>
        <ul className="mt-3 divide-y divide-slate-100 text-xs">
          {current.transfers.slice(0, 8).map((tr) => (
            <li key={`${tr.batch_id}-${tr.target_facility_id}`} className="py-2.5 text-slate-800">
              <strong className="text-sky-800">
                {facById.get(tr.source_facility_id)?.code} → {facById.get(tr.target_facility_id)?.code}
              </strong>{' '}
              | {medById.get(tr.medicine_id)?.name} ({tr.quantity} units, Lot {tr.lot_number}):{' '}
              <span className="text-slate-600">{tr.rationale}</span>
            </li>
          ))}
          {current.transfers.length === 0 && (
            <li className="py-4 text-center text-slate-600">
              No transfers recommended under these simulation constraints.
            </li>
          )}
        </ul>
      </section>
    </div>
  );
}
