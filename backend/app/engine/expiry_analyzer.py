"""FEFO batch-level expiry wastage analysis."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from app.engine.schemas import (
    BatchExpiryAssessment,
    BatchInput,
    ExpiryAction,
    ForecastResult,
    InTransitTransfer,
    MedicineInput,
    SimulationParams,
)


def analyze_expiry(
    medicines: list[MedicineInput],
    batches: list[BatchInput],
    forecasts: tuple[ForecastResult, ...],
    in_transit: list[InTransitTransfer],
    params: SimulationParams,
) -> tuple[BatchExpiryAssessment, ...]:
    """Simulate FEFO depletion per batch to identify avoidable expiry wastage."""
    ref_date = params.reference_date or date.today()
    med_by_id = {m.id: m for m in medicines}
    fc_by_key = {(f.facility_id, f.medicine_id): f for f in forecasts}

    outgoing_by_batch: dict[int, int] = defaultdict(int)
    for tr in in_transit:
        if tr.batch_id is not None:
            outgoing_by_batch[tr.batch_id] += tr.quantity

    batches_by_key: dict[tuple[int, int], list[BatchInput]] = defaultdict(list)
    for b in batches:
        if b.quantity > 0:
            batches_by_key[(b.facility_id, b.medicine_id)].append(b)

    assessments: list[BatchExpiryAssessment] = []

    for (fac_id, med_id), key_batches in batches_by_key.items():
        med = med_by_id.get(med_id)
        fc = fc_by_key.get((fac_id, med_id))
        if med is None or fc is None:
            continue

        sorted_batches = sorted(key_batches, key=lambda b: (b.expiry_date, b.id))
        max_days = max(
            max(((b.expiry_date - ref_date).days for b in sorted_batches), default=0),
            0,
        )
        curve_demands = [pt.predicted_demand for pt in fc.daily_curve]

        remaining: dict[int, float] = {
            b.id: float(max(0, b.quantity - outgoing_by_batch.get(b.id, 0))) for b in sorted_batches
        }
        consumed: dict[int, float] = {b.id: 0.0 for b in sorted_batches}

        if max_days > 0 and fc.daily_demand_mean > 0.0:
            # 1. Exact day-by-day FEFO over the forecast horizon
            sim_days = min(max_days, len(curve_demands))
            for d in range(sim_days):
                current_day = ref_date + timedelta(days=d)
                to_use = curve_demands[d]
                for b in sorted_batches:
                    if to_use <= 1e-9:
                        break
                    if b.expiry_date <= current_day:
                        continue
                    rem = remaining[b.id]
                    if rem <= 1e-9:
                        continue
                    used = min(rem, to_use)
                    remaining[b.id] = rem - used
                    consumed[b.id] += used
                    to_use -= used

            # 2. Analytical FEFO consumption beyond forecast horizon at constant daily_demand_mean
            if max_days > sim_days:
                cursor_day = float(sim_days)
                mean_d = fc.daily_demand_mean
                for b in sorted_batches:
                    rem = remaining[b.id]
                    if rem <= 1e-9:
                        continue
                    exp_day = float((b.expiry_date - ref_date).days)
                    if exp_day <= cursor_day:
                        continue
                    cap = (exp_day - cursor_day) * mean_d
                    used = min(rem, cap)
                    remaining[b.id] = rem - used
                    consumed[b.id] += used
                    cursor_day += used / mean_d

        for b in sorted_batches:
            days_to_exp = (b.expiry_date - ref_date).days
            net_qty = max(0, b.quantity - outgoing_by_batch.get(b.id, 0))
            if net_qty == 0:
                continue
            at_risk = max(0.0, remaining[b.id])
            at_risk_val = round(at_risk * med.unit_cost, 2)

            if days_to_exp <= 0:
                action = ExpiryAction.RETURN_OR_DISCOUNT
            elif at_risk >= max(3.0, 0.15 * net_qty) and days_to_exp <= 60:
                if days_to_exp >= med.min_usable_shelf_life_days + 1:
                    action = ExpiryAction.REDISTRIBUTE_PRIORITY
                else:
                    action = ExpiryAction.RETURN_OR_DISCOUNT
            elif days_to_exp <= 30 and net_qty > 0:
                action = ExpiryAction.CONSUME_FIRST
            else:
                action = ExpiryAction.HEALTHY

            assessments.append(
                BatchExpiryAssessment(
                    batch_id=b.id,
                    facility_id=fac_id,
                    medicine_id=med_id,
                    lot_number=b.lot_number,
                    quantity=net_qty,
                    expiry_date=b.expiry_date,
                    days_to_expiry=days_to_exp,
                    projected_consumed_before_expiry=round(consumed[b.id], 2),
                    at_risk_expiring_units=round(at_risk, 2),
                    at_risk_value=at_risk_val,
                    action=action,
                )
            )

    assessments.sort(key=lambda a: (-a.at_risk_value, a.days_to_expiry))
    return tuple(assessments)
