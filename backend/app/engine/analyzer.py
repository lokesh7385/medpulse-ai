"""Single pure entry point coordinating all supply intelligence engine stages."""

from __future__ import annotations

import time
from datetime import date

from app.engine.decision_explainer import CausalExplainer, ExplanationProvider
from app.engine.expiry_analyzer import analyze_expiry
from app.engine.forecaster import forecast_network
from app.engine.procurement_planner import plan_procurement
from app.engine.redistribution_optimizer import optimize_redistribution
from app.engine.schemas import (
    BatchInput,
    ConsumptionPoint,
    FacilityInput,
    InTransitTransfer,
    MedicineInput,
    NetworkAnalysisOutput,
    SimulationParams,
)


def analyze_network(
    facilities: list[FacilityInput],
    medicines: list[MedicineInput],
    batches: list[BatchInput],
    consumption: list[ConsumptionPoint],
    in_transit: list[InTransitTransfer],
    params: SimulationParams | None = None,
    explainer: ExplanationProvider | None = None,
) -> NetworkAnalysisOutput:
    """Run forecasting, FEFO expiry, MILP redistribution, procurement, and causal XAI."""
    t0 = time.perf_counter()
    cfg = params or SimulationParams()
    ref_date = cfg.reference_date or date.today()
    effective_cfg = SimulationParams(
        horizon_days=cfg.horizon_days,
        demand_multiplier=cfg.demand_multiplier,
        lead_time_delta_days=cfg.lead_time_delta_days,
        max_transit_distance_km=cfg.max_transit_distance_km,
        target_coverage_days=cfg.target_coverage_days,
        donor_safety_days=cfg.donor_safety_days,
        min_transfer_qty=cfg.min_transfer_qty,
        fixed_dispatch_cost=cfg.fixed_dispatch_cost,
        transport_cost_per_km_unit=cfg.transport_cost_per_km_unit,
        reference_date=ref_date,
    )

    forecasts = forecast_network(
        facilities=facilities,
        medicines=medicines,
        batches=batches,
        consumption=consumption,
        in_transit=in_transit,
        params=effective_cfg,
    )
    expiry_assessments = analyze_expiry(
        medicines=medicines,
        batches=batches,
        forecasts=forecasts,
        in_transit=in_transit,
        params=effective_cfg,
    )
    transfers = optimize_redistribution(
        facilities=facilities,
        medicines=medicines,
        batches=batches,
        forecasts=forecasts,
        expiry_assessments=expiry_assessments,
        in_transit=in_transit,
        params=effective_cfg,
    )
    procurements = plan_procurement(
        facilities=facilities,
        medicines=medicines,
        forecasts=forecasts,
        transfers=transfers,
        params=effective_cfg,
    )

    provider = explainer or CausalExplainer()
    explanations = provider.explain_network(
        facilities=facilities,
        medicines=medicines,
        forecasts=forecasts,
        expiry_assessments=expiry_assessments,
        transfers=transfers,
        procurements=procurements,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    return NetworkAnalysisOutput(
        reference_date=ref_date,
        forecasts=forecasts,
        expiry_assessments=expiry_assessments,
        transfers=transfers,
        procurements=procurements,
        explanations=explanations,
        solve_time_ms=elapsed_ms,
    )
