"""Adaptive demand forecaster coupled with day-by-day FEFO batch depletion."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from app.engine.schemas import (
    BatchInput,
    ConsumptionPoint,
    DailyForecastPoint,
    FacilityInput,
    ForecastMethod,
    ForecastResult,
    InTransitTransfer,
    MedicineInput,
    RiskLevel,
    SimulationParams,
)

_Z_95 = 1.6448536269514722  # One-sided 95% service-level z-score
_Z_95_TWO_SIDED = 1.959963984540054
_HOLT_PHI = 0.85
_HOLT_CUM_POWS = tuple(sum(_HOLT_PHI**k for k in range(1, h + 1)) for h in range(1, 61))


def _list_std(vals: list[float]) -> float:
    n = len(vals)
    if n <= 1:
        return 0.0
    mean = sum(vals) / n
    return math.sqrt(sum((v - mean) * (v - mean) for v in vals) / n)


def _build_contiguous_series(
    points: list[ConsumptionPoint],
    ref_ord: int,
    ord_cache: dict[date, int],
) -> tuple[list[float], int | None]:
    """Convert sparse consumption records into a contiguous daily list ending at ref_ord - 1."""
    if not points:
        return [], None

    by_ord: dict[int, float] = {}
    min_ord = ref_ord
    for pt in points:
        d = pt.date
        p_ord = ord_cache.get(d)
        if p_ord is None:
            p_ord = d.toordinal()
            ord_cache[d] = p_ord
        if p_ord < ref_ord:
            val = float(pt.units_consumed)
            by_ord[p_ord] = by_ord.get(p_ord, 0.0) + (val if val > 0.0 else 0.0)
            if p_ord < min_ord:
                min_ord = p_ord

    if not by_ord:
        return [], None

    total_days = ref_ord - min_ord
    arr = [0.0] * total_days
    for day_ord, val in by_ord.items():
        arr[day_ord - min_ord] = val
    return arr, min_ord


def _holt_seasonal_forecast(
    y: list[float],
    start_ord: int,
    ref_ord: int,
    horizon: int,
) -> tuple[list[float], float]:
    """Damped Holt linear trend with 7-day day-of-week seasonality."""
    n = len(y)
    alpha = 0.30
    beta = 0.10
    phi = 0.85

    overall_mean = sum(y) / n
    if overall_mean <= 1e-9:
        return [0.0] * horizon, 0.0

    start_dow = (start_ord + 6) % 7  # Python date.toordinal(): Jan 1 year 1 is Monday (0) -> (ord-1)%7!
    start_dow = (start_ord - 1) % 7
    dow_sums = [0.0] * 7
    dow_counts = [0] * 7
    for i, val in enumerate(y):
        dow = (start_dow + i) % 7
        dow_sums[dow] += val
        dow_counts[dow] += 1

    seasonal = [1.0] * 7
    for d in range(7):
        if dow_counts[d] > 0:
            raw_s = (dow_sums[d] / dow_counts[d]) / overall_mean
            seasonal[d] = min(1.75, max(0.55, raw_s))
    s_mean = sum(seasonal) / 7.0
    seasonal = [s / s_mean for s in seasonal]

    deseas = [val / seasonal[(start_dow + i) % 7] for i, val in enumerate(y)]

    init_window = min(7, n)
    level = sum(deseas[:init_window]) / init_window
    tail_mean = sum(deseas[-init_window:]) / init_window
    trend = (tail_mean - level) / max(1, n - init_window)

    fitted = [0.0] * n
    dow = start_dow
    for i, d_val in enumerate(deseas):
        s = seasonal[dow]
        pred_i = (level + phi * trend) * s
        fitted[i] = pred_i if pred_i > 0.0 else 0.0
        prev_level = level
        level = alpha * d_val + (1.0 - alpha) * (level + phi * trend)
        trend = beta * (level - prev_level) + (1.0 - beta) * phi * trend
        dow = 0 if dow == 6 else dow + 1

    res_start = 0 if n <= 28 else n - 28
    residuals = [y[i] - fitted[i] for i in range(res_start, n)]
    sigma = _list_std(residuals)

    forecast = [0.0] * horizon
    ref_dow = (ref_ord - 1) % 7
    if horizon <= len(_HOLT_CUM_POWS):
        dow = ref_dow
        for h in range(horizon):
            val = (level + _HOLT_CUM_POWS[h] * trend) * seasonal[dow]
            forecast[h] = val if val > 0.0 else 0.0
            dow = 0 if dow == 6 else dow + 1
    else:
        damped_cum = 0.0
        for h in range(1, horizon + 1):
            damped_cum += phi**h
            s = seasonal[(ref_dow + h - 1) % 7]
            val = (level + damped_cum * trend) * s
            forecast[h - 1] = val if val > 0.0 else 0.0

    return forecast, sigma


def _ewma_forecast(y: list[float], horizon: int) -> tuple[list[float], float]:
    """Exponentially weighted moving average for medium-length (7-20 day) histories."""
    alpha = 0.35
    level = y[0]
    residuals = [0.0] * len(y)
    for i, val in enumerate(y):
        residuals[i] = val - level
        level = alpha * val + (1.0 - alpha) * level

    sigma = _list_std(residuals)
    val_out = max(0.0, level)
    return [val_out] * horizon, sigma


def _croston_forecast(y: list[float], horizon: int) -> tuple[list[float], float]:
    """Croston SBA method for short (<7 days) or intermittent (>40% zero) demand."""
    n = len(y)
    if n == 0:
        return [0.0] * horizon, 0.0

    nonzero_idx = [i for i, v in enumerate(y) if v > 0.0]
    if not nonzero_idx:
        return [0.0] * horizon, 0.0

    if n < 7 or len(nonzero_idx) == 1:
        mean_val = sum(y) / n
        sigma = _list_std(y) if n > 1 else 0.25 * mean_val
        return [max(0.0, mean_val)] * horizon, sigma

    alpha = 0.25
    first = nonzero_idx[0]
    z = y[first]
    p = float(first + 1)
    q = 1.0
    for i in range(first + 1, n):
        if y[i] > 0.0:
            z = alpha * y[i] + (1.0 - alpha) * z
            p = alpha * q + (1.0 - alpha) * p
            q = 1.0
        else:
            q += 1.0

    rate = max(0.0, (1.0 - alpha / 2.0) * (z / max(1.0, p)))
    return [rate] * horizon, _list_std(y)


def _select_and_forecast(
    y: list[float],
    start_ord: int | None,
    ref_ord: int,
    horizon: int,
) -> tuple[ForecastMethod, list[float], float]:
    """Select forecasting algorithm based on history length and intermittency."""
    n = len(y)
    if n == 0:
        return ForecastMethod.CROSTON, [0.0] * horizon, 0.0

    zero_count = sum(1 for v in y if v <= 1e-9)
    if n < 7 or (zero_count / n) > 0.40:
        fc, sigma = _croston_forecast(y, horizon)
        return ForecastMethod.CROSTON, fc, sigma

    if n >= 21 and start_ord is not None:
        fc, sigma = _holt_seasonal_forecast(y, start_ord, ref_ord, horizon)
        return ForecastMethod.HOLT_SEASONAL, fc, sigma

    fc, sigma = _ewma_forecast(y, horizon)
    return ForecastMethod.EWMA, fc, sigma


@dataclass(slots=True)
class _LotState:
    expiry_date: date
    qty: float


def _deduct_outgoing_pipeline(
    batches: list[BatchInput],
    outgoing: list[InTransitTransfer],
    ref_date: date,
) -> list[_LotState]:
    """Build sorted active FEFO lots net of committed outgoing transfers."""
    specific_out: dict[int, float] = defaultdict(float)
    unassigned_out = 0.0
    for tr in outgoing:
        if tr.batch_id is not None:
            specific_out[tr.batch_id] += float(tr.quantity)
        else:
            unassigned_out += float(tr.quantity)

    active: list[_LotState] = []
    for b in sorted(batches, key=lambda item: (item.expiry_date, item.id)):
        if b.quantity <= 0 or b.expiry_date <= ref_date:
            continue
        rem = max(0.0, float(b.quantity) - specific_out.get(b.id, 0.0))
        if unassigned_out > 0.0 and rem > 0.0:
            take = min(rem, unassigned_out)
            rem -= take
            unassigned_out -= take
        if rem > 1e-9:
            active.append(_LotState(expiry_date=b.expiry_date, qty=rem))

    return active


def _simulate_fefo_horizon(
    initial_lots: list[_LotState],
    incoming: list[InTransitTransfer],
    demand_list: list[float],
    sigma: float,
    ref_date: date,
    dates_cache: list[date],
    spread_factors: list[float],
) -> tuple[tuple[DailyForecastPoint, ...], float]:
    """Simulate day-by-day FEFO depletion and batch expiry over the forecast horizon."""
    horizon = len(demand_list)
    lots: list[_LotState] = [_LotState(lot.expiry_date, lot.qty) for lot in initial_lots]
    arrivals_by_day: dict[int, list[tuple[date, float]]] = defaultdict(list)
    for tr in incoming:
        day_idx = max(0, tr.arrival_day_offset)
        exp_date = tr.expiry_date if tr.expiry_date is not None else ref_date + timedelta(days=365)
        arrivals_by_day[day_idx].append((exp_date, float(tr.quantity)))

    curve: list[DailyForecastPoint] = []
    stockout_day: float | None = None
    usable_stock = sum(lot.qty for lot in lots)
    lot_idx = 0
    n_lots = len(lots)

    dp_cls = DailyForecastPoint
    for d in range(horizon):
        current_date = dates_cache[d]

        # 1. Receive scheduled pipeline arrivals for day d
        if d in arrivals_by_day:
            active_tail = [lot for lot in lots[lot_idx:] if lot.qty > 1e-9]
            for exp_date, qty in arrivals_by_day[d]:
                if qty > 0.0 and exp_date > current_date:
                    active_tail.append(_LotState(expiry_date=exp_date, qty=qty))
                    usable_stock += qty
            active_tail.sort(key=lambda lot: lot.expiry_date)
            lots = active_tail
            lot_idx = 0
            n_lots = len(lots)

        # 2. Drop batches that expired on or before current_date
        expired_today = 0.0
        while lot_idx < n_lots and lots[lot_idx].expiry_date <= current_date:
            q_exp = lots[lot_idx].qty
            if q_exp > 1e-9:
                expired_today += q_exp
                usable_stock -= q_exp
            lot_idx += 1

        if usable_stock < 0.0:
            usable_stock = 0.0

        demand_d = demand_list[d]
        if stockout_day is None and demand_d > 1e-9 and usable_stock < demand_d:
            stockout_day = float(d) + (usable_stock / demand_d)

        # 3. Deplete today's demand in FEFO order
        to_consume = demand_d
        while lot_idx < n_lots and to_consume > 1e-9:
            cur_lot = lots[lot_idx]
            if cur_lot.qty <= to_consume:
                to_consume -= cur_lot.qty
                usable_stock -= cur_lot.qty
                cur_lot.qty = 0.0
                lot_idx += 1
            else:
                cur_lot.qty -= to_consume
                usable_stock -= to_consume
                to_consume = 0.0

        if usable_stock < 1e-9:
            usable_stock = 0.0
        spread = spread_factors[d] * sigma
        lb_val = demand_d - spread
        curve.append(
            dp_cls(
                day_offset=d,
                date=current_date,
                predicted_demand=demand_d,
                lower_bound=lb_val if lb_val > 0.0 else 0.0,
                upper_bound=demand_d + spread,
                projected_usable_stock=usable_stock,
                expired_today=expired_today,
            )
        )

    if stockout_day is not None:
        return tuple(curve), round(stockout_day, 2)

    # Stock lasted entire horizon; compute remaining FEFO coverage analytically in O(num_lots)
    mean_d = sum(demand_list) / horizon if horizon > 0 else 0.0
    if mean_d <= 1e-9:
        return tuple(curve), 999.0

    rem_days = float(horizon)
    cursor_day = float(horizon)
    for idx in range(lot_idx, n_lots):
        lot = lots[idx]
        if lot.qty <= 1e-9:
            continue
        lot_exp_day = float((lot.expiry_date - ref_date).days)
        if lot_exp_day <= cursor_day:
            continue
        max_consumable = (lot_exp_day - cursor_day) * mean_d
        consumed_from_lot = min(lot.qty, max_consumable)
        days_covered = consumed_from_lot / mean_d
        cursor_day += days_covered
        rem_days += days_covered
        if rem_days >= 999.0:
            return tuple(curve), 999.0

    return tuple(curve), round(min(999.0, rem_days), 2)


def forecast_network(
    facilities: list[FacilityInput],
    medicines: list[MedicineInput],
    batches: list[BatchInput],
    consumption: list[ConsumptionPoint],
    in_transit: list[InTransitTransfer],
    params: SimulationParams,
) -> tuple[ForecastResult, ...]:
    """Compute FEFO-coupled demand & stockout forecasts for every (facility, medicine)."""
    ref_date = params.reference_date or date.today()
    horizon = max(1, params.horizon_days)

    batches_by_key: dict[tuple[int, int], list[BatchInput]] = defaultdict(list)
    for b in batches:
        batches_by_key[(b.facility_id, b.medicine_id)].append(b)

    consumption_by_key: dict[tuple[int, int], list[ConsumptionPoint]] = defaultdict(list)
    for c in consumption:
        consumption_by_key[(c.facility_id, c.medicine_id)].append(c)

    incoming_by_key: dict[tuple[int, int], list[InTransitTransfer]] = defaultdict(list)
    outgoing_by_key: dict[tuple[int, int], list[InTransitTransfer]] = defaultdict(list)
    for tr in in_transit:
        incoming_by_key[(tr.target_facility_id, tr.medicine_id)].append(tr)
        outgoing_by_key[(tr.source_facility_id, tr.medicine_id)].append(tr)

    ref_ord = ref_date.toordinal()
    ord_cache: dict[date, int] = {}
    dates_cache = [ref_date + timedelta(days=d) for d in range(horizon)]
    spread_factors = [_Z_95_TWO_SIDED * math.sqrt(1.0 + 0.03 * d) for d in range(horizon)]

    results: list[ForecastResult] = []
    for fac in facilities:
        for med in medicines:
            key = (fac.id, med.id)
            series, start_ord = _build_contiguous_series(consumption_by_key.get(key, []), ref_ord, ord_cache)
            method, raw_fc, raw_sigma = _select_and_forecast(series, start_ord, ref_ord, horizon)

            mult = max(0.0, params.demand_multiplier)
            adj_fc = [max(0.0, v * mult) for v in raw_fc]
            daily_mean = sum(adj_fc) / len(adj_fc) if adj_fc else 0.0
            adj_sigma = max(raw_sigma * mult, 0.10 * daily_mean if daily_mean > 0 else 0.0)

            eff_lead_time = max(1, med.lead_time_days + params.lead_time_delta_days)
            safety_stock = _Z_95 * adj_sigma * math.sqrt(float(eff_lead_time))

            fac_batches = batches_by_key.get(key, [])
            on_hand = sum(b.quantity for b in fac_batches if b.quantity > 0 and b.expiry_date > ref_date)
            inc_list = incoming_by_key.get(key, [])
            out_list = outgoing_by_key.get(key, [])
            inc_qty = sum(t.quantity for t in inc_list)
            out_qty = min(on_hand, sum(t.quantity for t in out_list))
            effective_stock = max(0, on_hand - out_qty + inc_qty)

            initial_lots = _deduct_outgoing_pipeline(fac_batches, out_list, ref_date)
            curve, days_to_out = _simulate_fefo_horizon(
                initial_lots=initial_lots,
                incoming=inc_list,
                demand_list=adj_fc,
                sigma=adj_sigma,
                ref_date=ref_date,
                dates_cache=dates_cache,
                spread_factors=spread_factors,
            )

            stockout_date = (
                ref_date + timedelta(days=int(math.floor(days_to_out))) if days_to_out < 365.0 else None
            )

            spike_pct = 0.0
            if len(series) >= 14:
                recent_7 = sum(series[-7:]) / 7.0
                prior_slice = series[:-7]
                prior = sum(prior_slice) / len(prior_slice)
                if prior > 1e-6:
                    spike_pct = round(((recent_7 - prior) / prior) * 100.0, 1)

            if daily_mean <= 1e-9:
                risk = RiskLevel.SAFE
            elif days_to_out <= 4.5 or days_to_out < eff_lead_time * 0.6:
                risk = RiskLevel.CRITICAL
            elif days_to_out <= 7.5 or days_to_out <= float(eff_lead_time):
                risk = RiskLevel.HIGH
            elif days_to_out <= 14.0:
                risk = RiskLevel.MODERATE
            else:
                risk = RiskLevel.SAFE

            results.append(
                ForecastResult(
                    facility_id=fac.id,
                    medicine_id=med.id,
                    method=method,
                    daily_demand_mean=round(daily_mean, 3),
                    demand_std=round(adj_sigma, 3),
                    safety_stock=round(safety_stock, 2),
                    total_on_hand=on_hand,
                    incoming_pipeline=inc_qty,
                    outgoing_pipeline=out_qty,
                    effective_stock=effective_stock,
                    days_until_stockout=days_to_out,
                    projected_stockout_date=stockout_date,
                    risk_level=risk,
                    demand_spike_pct=spike_pct,
                    daily_curve=curve,
                )
            )

    return tuple(results)
