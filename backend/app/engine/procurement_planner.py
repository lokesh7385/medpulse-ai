"""Net-of-redistribution procurement & MOQ replenishment planner."""

from __future__ import annotations

import math
from collections import defaultdict

from app.engine.schemas import (
    FacilityInput,
    ForecastResult,
    MedicineInput,
    ProcurementRecommendation,
    RiskLevel,
    SimulationParams,
    TransferRecommendation,
)


def _round_to_moq(qty: int, moq: int) -> int:
    if qty <= 0:
        return 0
    if moq <= 1:
        return qty
    return int(math.ceil(qty / moq) * moq)


def plan_procurement(
    facilities: list[FacilityInput],
    medicines: list[MedicineInput],
    forecasts: tuple[ForecastResult, ...],
    transfers: tuple[TransferRecommendation, ...],
    params: SimulationParams,
) -> tuple[ProcurementRecommendation, ...]:
    """Generate MOQ-aware purchase plans net of planned & in-transit redistribution."""
    fac_by_id = {f.id: f for f in facilities}
    med_by_id = {m.id: m for m in medicines}

    inbound_planned: dict[tuple[int, int], int] = defaultdict(int)
    outbound_planned: dict[tuple[int, int], int] = defaultdict(int)
    for tr in transfers:
        inbound_planned[(tr.target_facility_id, tr.medicine_id)] += tr.quantity
        outbound_planned[(tr.source_facility_id, tr.medicine_id)] += tr.quantity

    plans: list[ProcurementRecommendation] = []
    for fc in forecasts:
        if fc.daily_demand_mean <= 1e-9:
            continue

        med = med_by_id[fc.medicine_id]
        fac = fac_by_id[fc.facility_id]
        eff_lead = max(1, med.lead_time_days + params.lead_time_delta_days)

        rop = fc.daily_demand_mean * float(eff_lead) + fc.safety_stock
        target_cov = max(params.target_coverage_days, float(eff_lead) + params.donor_safety_days)
        target_stock = fc.daily_demand_mean * target_cov + fc.safety_stock

        in_plan = inbound_planned.get((fc.facility_id, fc.medicine_id), 0)
        out_plan = outbound_planned.get((fc.facility_id, fc.medicine_id), 0)
        net_stock = max(0, fc.effective_stock + in_plan - out_plan)

        # Gross order if no redistribution existed vs net order after redistribution
        gross_needed = max(0, math.ceil(target_stock - fc.effective_stock)) if fc.effective_stock <= rop else 0
        gross_order = _round_to_moq(gross_needed, med.min_order_qty)

        net_needed = max(0, math.ceil(target_stock - net_stock)) if net_stock <= rop else 0
        rec_order = _round_to_moq(net_needed, med.min_order_qty)

        offset_qty = max(0, gross_order - rec_order)
        est_cost = round(rec_order * med.unit_cost, 2)
        cost_saved = round(offset_qty * med.unit_cost, 2)

        if rec_order == 0 and offset_qty == 0:
            continue

        post_cov = net_stock / max(fc.daily_demand_mean, 0.01)
        if rec_order == 0:
            urgency = RiskLevel.SAFE
        elif post_cov <= 4.5:
            urgency = RiskLevel.CRITICAL
        elif post_cov <= float(eff_lead):
            urgency = RiskLevel.HIGH
        else:
            urgency = RiskLevel.MODERATE

        if rec_order == 0 and offset_qty > 0:
            rationale = (
                f"Order deferred at {fac.name}: {in_plan} inbound transfer units lift net stock "
                f"above ROP ({rop:.0f}), saving ${cost_saved:,.2f} in immediate procurement."
            )
        else:
            rationale = (
                f"Order {rec_order} {med.unit_label} (MOQ {med.min_order_qty}, {eff_lead}d lead time) "
                f"for {fac.name}; net stock {net_stock} is below ROP {rop:.0f}. "
                f"Redistribution offset {offset_qty} units (${cost_saved:,.2f} saved)."
            )

        plans.append(
            ProcurementRecommendation(
                facility_id=fc.facility_id,
                medicine_id=fc.medicine_id,
                current_on_hand=fc.total_on_hand,
                net_post_redistribution_stock=net_stock,
                reorder_point=round(rop, 1),
                target_stock=round(target_stock, 1),
                gross_order_qty=gross_order,
                redistribution_offset_qty=offset_qty,
                recommended_order_qty=rec_order,
                estimated_cost=est_cost,
                cost_saved_via_redistribution=cost_saved,
                urgency=urgency,
                rationale=rationale,
            )
        )

    plans.sort(
        key=lambda p: (-p.recommended_order_qty * (1 if p.urgency == RiskLevel.CRITICAL else 0), -p.estimated_cost)
    )
    return tuple(plans)
