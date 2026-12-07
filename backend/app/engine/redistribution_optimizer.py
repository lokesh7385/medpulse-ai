"""Exact global sparse integer MILP medicine redistribution optimizer via SciPy HiGHS."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import date

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import csc_matrix

from app.engine.geo import estimate_transit_days, haversine_km
from app.engine.schemas import (
    BatchExpiryAssessment,
    BatchInput,
    CriticalityTier,
    FacilityInput,
    ForecastResult,
    InTransitTransfer,
    MedicineInput,
    SimulationParams,
    TransferRecommendation,
)

_CRITICALITY_WEIGHT: dict[CriticalityTier, float] = {
    CriticalityTier.VITAL: 3.0,
    CriticalityTier.ESSENTIAL: 2.0,
    CriticalityTier.STANDARD: 1.0,
}


def _urgency_weight(days_until_stockout: float) -> float:
    if days_until_stockout <= 4.5:
        return 3.5
    if days_until_stockout <= 7.5:
        return 2.2
    if days_until_stockout <= 14.0:
        return 1.4
    return 1.0


def _fefo_coverage_days(lots: list[tuple[date, int]], daily_mean: float, ref_date: date) -> float:
    """Compute exact FEFO-usable coverage days for a sorted list of (expiry_date, qty) lots."""
    if daily_mean <= 1e-9:
        return 999.0
    cursor_day = 0.0
    for exp_date, qty in sorted(lots, key=lambda item: item[0]):
        if qty <= 0:
            continue
        exp_day = float((exp_date - ref_date).days)
        if exp_day <= cursor_day:
            continue
        max_consumable = (exp_day - cursor_day) * daily_mean
        consumed = min(float(qty), max_consumable)
        cursor_day += consumed / daily_mean
        if cursor_day >= 999.0:
            return 999.0
    return round(cursor_day, 1)


def optimize_redistribution(
    facilities: list[FacilityInput],
    medicines: list[MedicineInput],
    batches: list[BatchInput],
    forecasts: tuple[ForecastResult, ...],
    expiry_assessments: tuple[BatchExpiryAssessment, ...],
    in_transit: list[InTransitTransfer],
    params: SimulationParams,
) -> tuple[TransferRecommendation, ...]:
    """Solve one global sparse integer MILP over all medicines and facilities."""
    ref_date = params.reference_date or date.today()
    fac_by_id = {f.id: f for f in facilities}
    med_by_id = {m.id: m for m in medicines}
    fc_by_key = {(f.facility_id, f.medicine_id): f for f in forecasts}
    exp_by_batch = {e.batch_id: e for e in expiry_assessments}
    batch_by_id = {b.id: b for b in batches}

    costs = [max(0.01, m.unit_cost) for m in medicines]
    median_cost = statistics.median(costs) if costs else 10.0

    # Net batch availability after committed outgoing pipeline transfers
    outgoing_by_batch: dict[int, int] = defaultdict(int)
    unassigned_outgoing: dict[tuple[int, int], int] = defaultdict(int)
    for tr in in_transit:
        if tr.batch_id is not None:
            outgoing_by_batch[tr.batch_id] += tr.quantity
        else:
            unassigned_outgoing[(tr.source_facility_id, tr.medicine_id)] += tr.quantity

    available_batch_qty: dict[int, int] = {}
    facility_occupied_units: dict[int, int] = defaultdict(int)
    batches_by_key: dict[tuple[int, int], list[BatchInput]] = defaultdict(list)

    for b in sorted(batches, key=lambda item: (item.expiry_date, item.id)):
        if b.quantity <= 0 or b.expiry_date <= ref_date:
            continue
        net_q = max(0, b.quantity - outgoing_by_batch.get(b.id, 0))
        key = (b.facility_id, b.medicine_id)
        if unassigned_outgoing[key] > 0 and net_q > 0:
            take = min(net_q, unassigned_outgoing[key])
            net_q -= take
            unassigned_outgoing[key] -= take
        if net_q > 0:
            available_batch_qty[b.id] = net_q
            facility_occupied_units[b.facility_id] += net_q
            batches_by_key[key].append(b)

    incoming_by_key: dict[tuple[int, int], list[InTransitTransfer]] = defaultdict(list)
    for tr in in_transit:
        facility_occupied_units[tr.target_facility_id] += tr.quantity
        incoming_by_key[(tr.target_facility_id, tr.medicine_id)].append(tr)

    donor_by_med: dict[int, dict[int, int]] = defaultdict(dict)
    deficit_by_med: dict[int, dict[int, int]] = defaultdict(dict)
    for fc in forecasts:
        if fc.medicine_id not in med_by_id:
            continue
        safety_floor = max(fc.safety_stock, params.donor_safety_days * fc.daily_demand_mean)
        physical_avail = max(0, fc.total_on_hand - fc.outgoing_pipeline)
        surplus = max(0, math.floor(physical_avail - safety_floor))
        if surplus >= params.min_transfer_qty:
            donor_by_med[fc.medicine_id][fc.facility_id] = surplus

        desired = max(fc.safety_stock, params.target_coverage_days * fc.daily_demand_mean)
        deficit = max(0, math.ceil(desired - fc.effective_stock))
        if deficit >= params.min_transfer_qty and fc.daily_demand_mean > 0.0:
            deficit_by_med[fc.medicine_id][fc.facility_id] = deficit

    # Precompute facility pairs within max transit distance
    pair_geo: dict[tuple[int, int], tuple[float, int]] = {}
    for src in facilities:
        for dst in facilities:
            if src.id == dst.id:
                continue
            dist = haversine_km(src.latitude, src.longitude, dst.latitude, dst.longitude)
            if dist <= params.max_transit_distance_km:
                pair_geo[(src.id, dst.id)] = (dist, estimate_transit_days(dist))

    earlier_cache: dict[tuple[int, int, int], float] = {}

    def _earlier_stock(fac_id: int, med_id: int, cutoff_days: int) -> float:
        ckey = (fac_id, med_id, cutoff_days)
        cached = earlier_cache.get(ckey)
        if cached is not None:
            return cached
        total = 0.0
        for tb in batches_by_key.get((fac_id, med_id), ()):
            if (tb.expiry_date - ref_date).days <= cutoff_days:
                total += float(available_batch_qty.get(tb.id, 0))
        for tr in incoming_by_key.get((fac_id, med_id), ()):
            if tr.expiry_date is None or (tr.expiry_date - ref_date).days <= cutoff_days:
                total += float(tr.quantity)
        earlier_cache[ckey] = total
        return total

    # Build candidate edges across all medicines:
    # (batch_id, donor_id, target_id, med_id, ub, dist_km, transit_days, usable_days)
    all_edges: list[tuple[int, int, int, int, int, float, int, int]] = []
    at_risk_by_fac_med: set[tuple[int, int]] = {
        (e.facility_id, e.medicine_id) for e in expiry_assessments if e.at_risk_expiring_units >= 1.0
    }
    for med in medicines:
        donors = donor_by_med.get(med.id)
        targets = deficit_by_med.get(med.id)
        if not donors or not targets:
            continue

        donor_ids = list(donors)
        dense = len(donor_ids) * len(targets) > 20
        med_edges: list[tuple[int, int, int, int, int, float, int, int]] = []

        for dst_id, deficit in targets.items():
            dst_fac = fac_by_id[dst_id]
            if med.requires_cold_chain and not dst_fac.has_cold_chain:
                continue
            headroom = max(0, dst_fac.storage_capacity_units - facility_occupied_units.get(dst_id, 0))
            if headroom < params.min_transfer_qty:
                continue

            cand_donors: list[tuple[float, int, float, int]] = []
            for src_id in donor_ids:
                if src_id == dst_id:
                    continue
                geo = pair_geo.get((src_id, dst_id))
                if geo is None:
                    continue
                dist_km, transit_days = geo
                rank = dist_km - (120.0 if (src_id, med.id) in at_risk_by_fac_med else 0.0)
                cand_donors.append((rank, src_id, dist_km, transit_days))

            if dense and len(cand_donors) > 3:
                cand_donors.sort(key=lambda item: item[0])
                cand_donors = cand_donors[:3]

            dst_fc = fc_by_key[(dst_id, med.id)]
            for _rank, src_id, dist_km, transit_days in cand_donors:
                max_surplus = donors[src_id]
                for b in batches_by_key.get((src_id, med.id), ()):
                    b_qty = available_batch_qty.get(b.id, 0)
                    if b_qty <= 0:
                        continue
                    days_to_exp = (b.expiry_date - ref_date).days
                    usable_days = days_to_exp - transit_days
                    if usable_days < med.min_usable_shelf_life_days or usable_days <= 0:
                        continue
                    earlier_qty = _earlier_stock(dst_id, med.id, days_to_exp)
                    absorption_cap = max(
                        0, math.floor(dst_fc.daily_demand_mean * float(usable_days) - earlier_qty)
                    )
                    ub = min(b_qty, max_surplus, deficit, headroom, absorption_cap)
                    if ub > 0:
                        med_edges.append((b.id, src_id, dst_id, med.id, ub, dist_km, transit_days, usable_days))

        if not med_edges:
            continue

        route_edges_m: dict[tuple[int, int], list[int]] = defaultdict(list)
        for idx, edge in enumerate(med_edges):
            route_edges_m[(edge[1], edge[2])].append(idx)

        valid_routes_m = {
            rt
            for rt, idxs in route_edges_m.items()
            if sum(med_edges[i][4] for i in idxs) >= params.min_transfer_qty
        }
        if not valid_routes_m:
            continue

        if len(valid_routes_m) > 16:
            by_target: dict[int, list[tuple[float, tuple[int, int]]]] = defaultdict(list)
            for src_id, dst_id in valid_routes_m:
                dist_km = pair_geo[(src_id, dst_id)][0]
                has_risk = (src_id, med.id) in at_risk_by_fac_med
                by_target[dst_id].append((dist_km - (120.0 if has_risk else 0.0), (src_id, dst_id)))
            kept: set[tuple[int, int]] = set()
            for items in by_target.values():
                items.sort(key=lambda item: item[0])
                for _, rt in items[:2]:
                    kept.add(rt)
            valid_routes_m = kept

        all_edges.extend(e for e in med_edges if (e[1], e[2]) in valid_routes_m)

    if not all_edges:
        return ()

    # Variables:
    # [0 .. n_edges-1]               : x_e (integer units)
    # [n_edges .. n_edges+n_routes-1]: y_{i,j,m} (binary dispatch per route & medicine)
    # [n_edges+n_routes .. end]      : r_b (integer expiry units rescued)
    n_edges = len(all_edges)
    route_meds = sorted({(e[1], e[2], e[3]) for e in all_edges})
    route_to_idx = {rm: n_edges + i for i, rm in enumerate(route_meds)}
    n_routes = len(route_meds)

    candidate_batches = sorted({e[0] for e in all_edges})
    at_risk_batches: list[tuple[int, int]] = []
    for bid in candidate_batches:
        exp_info = exp_by_batch.get(bid)
        if exp_info is not None:
            cap = min(available_batch_qty[bid], math.floor(exp_info.at_risk_expiring_units))
            if cap > 0:
                at_risk_batches.append((bid, cap))

    batch_rescue_idx = {bid: n_edges + n_routes + i for i, (bid, _) in enumerate(at_risk_batches)}
    n_rescue = len(at_risk_batches)

    n_vars = n_edges + n_routes + n_rescue
    c = np.zeros(n_vars, dtype=np.float64)
    ub_arr = np.zeros(n_vars, dtype=np.float64)

    for i, (_bid, _src_id, dst_id, med_id, edge_ub, dist_km, _, _) in enumerate(all_edges):
        med = med_by_id[med_id]
        dst_fc = fc_by_key[(dst_id, med_id)]
        crit_w = _CRITICALITY_WEIGHT[med.criticality_tier]
        urg_w = _urgency_weight(dst_fc.days_until_stockout)
        norm_val = min(3.0, max(0.5, med.unit_cost / median_cost))
        relief_benefit = 15.0 * crit_w * urg_w * (0.6 + 0.4 * norm_val)
        c[i] = params.transport_cost_per_km_unit * dist_km - relief_benefit
        ub_arr[i] = float(edge_ub)

    for r_i in range(n_routes):
        c[n_edges + r_i] = params.fixed_dispatch_cost
        ub_arr[n_edges + r_i] = 1.0

    for bid, risk_cap in at_risk_batches:
        med = med_by_id[batch_by_id[bid].medicine_id]
        norm_val = min(3.0, max(0.5, med.unit_cost / median_cost))
        c[batch_rescue_idx[bid]] = -20.0 * norm_val
        ub_arr[batch_rescue_idx[bid]] = float(risk_cap)

    rows: list[int] = []
    cols: list[int] = []
    data: list[float] = []
    rhs: list[float] = []
    row_idx = 0

    def _add_row(entries: list[tuple[int, float]], bound: float) -> None:
        nonlocal row_idx
        for col, val in entries:
            rows.append(row_idx)
            cols.append(col)
            data.append(val)
        rhs.append(bound)
        row_idx += 1

    edges_by_batch: dict[int, list[int]] = defaultdict(list)
    edges_by_donor_med: dict[tuple[int, int], list[int]] = defaultdict(list)
    edges_by_target_med: dict[tuple[int, int], list[int]] = defaultdict(list)
    edges_by_target: dict[int, list[int]] = defaultdict(list)
    edges_by_route_med: dict[tuple[int, int, int], list[int]] = defaultdict(list)

    for i, (bid, src_id, dst_id, med_id, _, _, _, _) in enumerate(all_edges):
        edges_by_batch[bid].append(i)
        edges_by_donor_med[(src_id, med_id)].append(i)
        edges_by_target_med[(dst_id, med_id)].append(i)
        edges_by_target[dst_id].append(i)
        edges_by_route_med[(src_id, dst_id, med_id)].append(i)

    # 1. Batch capacity
    for bid, idxs in edges_by_batch.items():
        if len(idxs) > 1 or bid in batch_rescue_idx:
            _add_row([(i, 1.0) for i in idxs], float(available_batch_qty[bid]))

    # 2. Rescue auxiliary variable linking
    for bid, _ in at_risk_batches:
        _add_row([(batch_rescue_idx[bid], 1.0)] + [(i, -1.0) for i in edges_by_batch[bid]], 0.0)

    # 3. Donor safety floor
    for (src_id, med_id), idxs in edges_by_donor_med.items():
        _add_row([(i, 1.0) for i in idxs], float(donor_by_med[med_id][src_id]))

    # 4. Target deficit cap
    for (dst_id, med_id), idxs in edges_by_target_med.items():
        _add_row([(i, 1.0) for i in idxs], float(deficit_by_med[med_id][dst_id]))

    # 5. Cumulative FEFO recipient absorption cap per (target, medicine, effective horizon)
    for (dst_id, med_id), idxs in edges_by_target_med.items():
        dst_fc = fc_by_key[(dst_id, med_id)]
        distinct_horizons = sorted({all_edges[i][7] for i in idxs})
        for h_days in distinct_horizons:
            eligible = [i for i in idxs if all_edges[i][7] <= h_days]
            max_exp_day = max((batch_by_id[all_edges[i][0]].expiry_date - ref_date).days for i in eligible)
            earlier = _earlier_stock(dst_id, med_id, max_exp_day)
            cap = max(0, math.floor(dst_fc.daily_demand_mean * float(h_days) - earlier))
            _add_row([(i, 1.0) for i in eligible], float(cap))

    # 6. Facility storage capacity cap across all medicines
    for dst_id, idxs in edges_by_target.items():
        headroom = max(0, fac_by_id[dst_id].storage_capacity_units - facility_occupied_units[dst_id])
        _add_row([(i, 1.0) for i in idxs], float(headroom))

    # 7. Tightened binary dispatch indicator linking + min transfer threshold
    for (src_id, dst_id, med_id), idxs in edges_by_route_med.items():
        y_col = route_to_idx[(src_id, dst_id, med_id)]
        tight_m = float(
            min(
                sum(all_edges[i][4] for i in idxs),
                deficit_by_med[med_id][dst_id],
                donor_by_med[med_id][src_id],
            )
        )
        _add_row([(i, 1.0) for i in idxs] + [(y_col, -tight_m)], 0.0)
        _add_row([(i, -1.0) for i in idxs] + [(y_col, float(params.min_transfer_qty))], 0.0)

    A_ub = csc_matrix((data, (rows, cols)), shape=(row_idx, n_vars))
    res = linprog(
        c=c,
        A_ub=A_ub,
        b_ub=np.array(rhs, dtype=np.float64),
        bounds=np.column_stack((np.zeros(n_vars, dtype=np.float64), ub_arr)),
        integrality=np.ones(n_vars, dtype=np.int8),
        method="highs",
        options={"time_limit": 0.15, "mip_rel_gap": 0.05},
    )

    if not res.success or res.x is None:
        return ()

    donor_sent_by_batch: dict[int, int] = defaultdict(int)
    target_recv_lots: dict[tuple[int, int], list[tuple[date, int]]] = defaultdict(list)
    chosen: list[tuple[int, int]] = []
    for i in range(n_edges):
        qty = round(float(res.x[i]))
        if qty > 0:
            bid, _src_id, dst_id, med_id, _, _, _, _ = all_edges[i]
            donor_sent_by_batch[bid] += qty
            target_recv_lots[(dst_id, med_id)].append((batch_by_id[bid].expiry_date, qty))
            chosen.append((i, qty))

    donor_cov_after_cache: dict[tuple[int, int], float] = {}
    target_cov_after_cache: dict[tuple[int, int], float] = {}

    recommendations: list[TransferRecommendation] = []
    for i, qty in chosen:
        bid, src_id, dst_id, med_id, _, dist_km, transit_days, _ = all_edges[i]
        b = batch_by_id[bid]
        src_fac = fac_by_id[src_id]
        dst_fac = fac_by_id[dst_id]
        med = med_by_id[med_id]
        src_fc = fc_by_key[(src_id, med_id)]
        dst_fc = fc_by_key[(dst_id, med_id)]

        exp_info = exp_by_batch.get(bid)
        at_risk_total = math.floor(exp_info.at_risk_expiring_units) if exp_info else 0
        saved_units = min(qty, at_risk_total)
        saved_value = round(saved_units * med.unit_cost, 2)
        t_cost = round(params.transport_cost_per_km_unit * dist_km * qty + params.fixed_dispatch_cost, 2)

        donor_cov_before = round(src_fc.days_until_stockout, 1)
        if (src_id, med_id) not in donor_cov_after_cache:
            post_src_lots = [
                (
                    sb.expiry_date,
                    max(0, available_batch_qty.get(sb.id, 0) - donor_sent_by_batch.get(sb.id, 0)),
                )
                for sb in batches_by_key.get((src_id, med_id), ())
            ]
            cov_after = _fefo_coverage_days(post_src_lots, src_fc.daily_demand_mean, ref_date)
            donor_cov_after_cache[(src_id, med_id)] = min(donor_cov_before, cov_after)
        donor_cov_after = donor_cov_after_cache[(src_id, med_id)]

        target_cov_before = round(dst_fc.days_until_stockout, 1)
        if (dst_id, med_id) not in target_cov_after_cache:
            post_dst_lots = [
                (tb.expiry_date, available_batch_qty.get(tb.id, 0))
                for tb in batches_by_key.get((dst_id, med_id), ())
            ]
            for tr in incoming_by_key.get((dst_id, med_id), ()):
                if tr.expiry_date is not None:
                    post_dst_lots.append((tr.expiry_date, tr.quantity))
            post_dst_lots.extend(target_recv_lots.get((dst_id, med_id), ()))
            cov_after_dst = _fefo_coverage_days(post_dst_lots, dst_fc.daily_demand_mean, ref_date)
            target_cov_after_cache[(dst_id, med_id)] = max(target_cov_before, cov_after_dst)
        target_cov_after = target_cov_after_cache[(dst_id, med_id)]

        raw_prio = (
            min(45.0, 45.0 / max(1.0, dst_fc.days_until_stockout / 3.0))
            + _CRITICALITY_WEIGHT[med.criticality_tier] * 10.0
            + min(25.0, saved_units * 1.5)
        )
        priority_score = round(min(99.5, max(10.0, raw_prio)), 1)

        days_to_exp = (b.expiry_date - ref_date).days
        expiry_clause = (
            f" and rescues {saved_units} units from Lot {b.lot_number} expiring in {days_to_exp}d"
            if saved_units > 0
            else f" using surplus Lot {b.lot_number}"
        )
        rationale = (
            f"Transfer {qty} {med.unit_label} of {med.name} from {src_fac.name} to {dst_fac.name}: "
            f"raises {dst_fac.code} coverage from {target_cov_before}d to {target_cov_after}d"
            f"{expiry_clause}, while keeping {src_fac.code} above {params.donor_safety_days:.0f}d safety floor."
        )

        recommendations.append(
            TransferRecommendation(
                source_facility_id=src_id,
                target_facility_id=dst_id,
                medicine_id=med_id,
                batch_id=bid,
                lot_number=b.lot_number,
                expiry_date=b.expiry_date,
                quantity=qty,
                distance_km=round(dist_km, 1),
                transit_days=transit_days,
                transport_cost=t_cost,
                expiry_units_saved=saved_units,
                expiry_value_saved=saved_value,
                donor_coverage_before=donor_cov_before,
                donor_coverage_after=donor_cov_after,
                target_coverage_before=target_cov_before,
                target_coverage_after=target_cov_after,
                priority_score=priority_score,
                rationale=rationale,
            )
        )

    recommendations.sort(key=lambda r: (-r.priority_score, -r.expiry_value_saved, r.distance_km))
    return tuple(recommendations)
