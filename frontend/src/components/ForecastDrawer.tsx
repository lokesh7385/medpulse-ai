import { useEffect, useRef, useState } from 'react';
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Snowflake, X, Package } from 'lucide-react';
import { api } from '../api/client';
import type { Facility, ForecastDetail, Medicine, SimulationQuery } from '../types/supply';
import { RiskBadge } from './RiskBadge';
import { useModalFocus } from './useModalFocus';

interface Props {
  facility: Facility | null;
  medicine: Medicine | null;
  sim: SimulationQuery;
  onClose: () => void;
}

export function ForecastDrawer({ facility, medicine, sim, onClose }: Props) {
  const [detail, setDetail] = useState<ForecastDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  useModalFocus(dialogRef, onClose, Boolean(facility && medicine));

  useEffect(() => {
    if (!facility || !medicine) return;
    const ctrl = new AbortController();
    setDetail(null);
    setLoading(true);
    setError(null);
    api
      .forecastDetail(facility.id, medicine.id, sim, ctrl.signal)
      .then((next) => {
        if (!ctrl.signal.aborted) setDetail(next);
      })
      .catch((err: unknown) => {
        if (ctrl.signal.aborted || (err instanceof Error && err.name === 'AbortError')) return;
        setError(err instanceof Error ? err.message : 'Failed to load forecast detail');
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, [facility, medicine, sim]);

  if (!facility || !medicine) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="forecast-drawer-title"
      onClick={onClose}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="h-full w-full max-w-2xl overflow-y-auto overscroll-contain bg-white p-6 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-slate-200 pb-4">
          <div className="min-w-0">
            <h2 id="forecast-drawer-title" className="text-xl font-bold text-slate-900">
              {facility.name} — {medicine.name}
            </h2>
            <p className="mt-0.5 text-xs font-medium text-sky-800">
              FEFO-Coupled 30-Day Forecast &amp; Batch Depletion
            </p>
            <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-700">
              <span className="rounded bg-slate-100 px-2 py-0.5 font-mono">{facility.code}</span>
              <span className="rounded bg-slate-100 px-2 py-0.5 font-mono">{medicine.code}</span>
              <span className="rounded bg-slate-100 px-2 py-0.5">{medicine.criticality_tier}</span>
              {medicine.requires_cold_chain && (
                <span className="inline-flex items-center gap-1 rounded bg-cyan-50 px-2 py-0.5 text-cyan-800">
                  <Snowflake className="h-3 w-3 shrink-0" aria-hidden="true" /> Cold Chain
                </span>
              )}
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close forecast drawer"
            className="inline-flex min-h-10 min-w-10 shrink-0 items-center justify-center rounded-lg p-2 text-slate-600 hover:bg-slate-100 hover:text-slate-900"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>

        {loading && (
          <div className="mt-6 space-y-3" aria-live="polite">
            <div className="h-20 animate-pulse rounded-xl bg-slate-100" />
            <div className="h-64 animate-pulse rounded-xl bg-slate-100" />
            <p className="text-center text-xs text-slate-600">Computing FEFO trajectory...</p>
          </div>
        )}
        {error && (
          <div role="alert" className="mt-4 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
            {error}
          </div>
        )}

        {detail && !loading && (
          <div className="mt-5 space-y-6">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <div className="text-xs text-slate-600">Risk Status</div>
                <div className="mt-1">
                  <RiskBadge risk={detail.forecast.risk_level} />
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <div className="text-xs text-slate-600">Days to Stockout</div>
                <div className="mt-1 tabular-nums text-lg font-bold text-slate-900">
                  {detail.forecast.days_until_stockout >= 365
                    ? '365+ d'
                    : `${detail.forecast.days_until_stockout.toFixed(1)} d`}
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <div className="text-xs text-slate-600">Daily Demand</div>
                <div className="mt-1 tabular-nums text-lg font-bold text-slate-900">
                  {detail.forecast.daily_demand_mean.toFixed(2)} {medicine.unit_label}
                </div>
                <div className="text-[11px] text-slate-600">{detail.forecast.method}</div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <div className="text-xs text-slate-600">Safety Stock (95%)</div>
                <div className="mt-1 tabular-nums text-lg font-bold text-slate-900">
                  {detail.forecast.safety_stock.toFixed(1)} {medicine.unit_label}
                </div>
                <div className="tabular-nums text-[11px] text-slate-600">
                  On Hand: {detail.forecast.total_on_hand}
                </div>
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 p-4">
              <h3 className="text-sm font-semibold text-slate-800">
                30-Day Projected Usable Stock (FEFO Depletion) vs. Daily Demand
              </h3>
              <div role="img" className="mt-3 h-64 w-full" aria-label="30-day stock and demand forecast chart">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart data={detail.daily_curve}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="date" tick={{ fontSize: 11 }} tickFormatter={(v: string) => v.slice(5)} />
                    <YAxis
                      yAxisId="left"
                      tick={{ fontSize: 11 }}
                      label={{ value: 'Stock', angle: -90, position: 'insideLeft', style: { fontSize: 11, fill: '#0369a1' } }}
                    />
                    <YAxis
                      yAxisId="right"
                      orientation="right"
                      tick={{ fontSize: 11 }}
                      label={{ value: 'Demand/d', angle: 90, position: 'insideRight', style: { fontSize: 11, fill: '#b45309' } }}
                    />
                    <Tooltip />
                    <Legend
                      wrapperStyle={{ fontSize: 12 }}
                      formatter={(value: string) => <span className="font-medium text-slate-700">{value}</span>}
                    />
                    <Area
                      yAxisId="left"
                      type="monotone"
                      dataKey="projected_usable_stock"
                      name="Usable Stock"
                      fill="#bae6fd"
                      stroke="#0284c7"
                      strokeWidth={2}
                    />
                    <Area
                      yAxisId="right"
                      type="monotone"
                      dataKey="upper_bound"
                      name="Demand 95% Upper"
                      fill="#fde68a"
                      fillOpacity={0.35}
                      stroke="none"
                    />
                    <Line
                      yAxisId="right"
                      type="monotone"
                      dataKey="predicted_demand"
                      name="Predicted Demand/day"
                      stroke="#d97706"
                      strokeWidth={2}
                      dot={false}
                    />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
              <details className="mt-3 text-xs">
                <summary className="cursor-pointer font-semibold text-sky-800">View forecast data table</summary>
                <div className="mt-2 max-h-64 overflow-auto overscroll-contain rounded-lg border border-slate-200">
                  <table className="min-w-full divide-y divide-slate-200">
                    <caption className="sr-only">Daily stock and demand forecast values</caption>
                    <thead className="bg-slate-50 text-start font-semibold text-slate-700">
                      <tr>
                        <th className="px-3 py-2">Date</th>
                        <th className="px-3 py-2">Demand</th>
                        <th className="px-3 py-2">95% range</th>
                        <th className="px-3 py-2">Usable stock</th>
                        <th className="px-3 py-2">Expired</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {detail.daily_curve.map((point) => (
                        <tr key={point.day_offset}>
                          <td className="px-3 py-2">{point.date}</td>
                          <td className="px-3 py-2">{point.predicted_demand.toFixed(2)}</td>
                          <td className="px-3 py-2">{point.lower_bound.toFixed(2)}–{point.upper_bound.toFixed(2)}</td>
                          <td className="px-3 py-2">{point.projected_usable_stock.toFixed(2)}</td>
                          <td className="px-3 py-2">{point.expired_today.toFixed(2)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </details>
            </div>

            <div>
              <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-800">
                <Package className="h-4 w-4 text-sky-700" aria-hidden="true" />
                Active FEFO Lots ({detail.batches.length})
              </h3>
              <div className="mt-2 overflow-hidden rounded-lg border border-slate-200">
                <table className="min-w-full divide-y divide-slate-200 text-sm">
                  <thead className="bg-slate-50 text-start text-xs font-semibold text-slate-700">
                    <tr>
                      <th className="px-3 py-2">Lot #</th>
                      <th className="px-3 py-2">Quantity</th>
                      <th className="px-3 py-2">Expiry Date</th>
                      <th className="px-3 py-2">Received</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {detail.batches.map((b) => (
                      <tr key={b.id}>
                        <td className="px-3 py-2 font-mono text-xs">{b.lot_number}</td>
                        <td className="px-3 py-2 font-semibold">
                          {b.quantity} {medicine.unit_label}
                        </td>
                        <td className="px-3 py-2">{b.expiry_date}</td>
                        <td className="px-3 py-2 text-slate-600">{b.received_date}</td>
                      </tr>
                    ))}
                    {detail.batches.length === 0 && (
                      <tr>
                        <td colSpan={4} className="px-3 py-4 text-center text-slate-600">
                          No active inventory batches at this facility.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
