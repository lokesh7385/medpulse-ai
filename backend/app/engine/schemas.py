"""Immutable domain DTOs for the pure supply intelligence engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum


class CriticalityTier(StrEnum):
    """Clinical criticality classification of a medicine."""

    VITAL = "VITAL"
    ESSENTIAL = "ESSENTIAL"
    STANDARD = "STANDARD"


class RiskLevel(StrEnum):
    """Predicted stockout severity tier."""

    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MODERATE = "MODERATE"
    SAFE = "SAFE"


class ExpiryAction(StrEnum):
    """Recommended inventory action for an expiring batch."""

    REDISTRIBUTE_PRIORITY = "REDISTRIBUTE_PRIORITY"
    CONSUME_FIRST = "CONSUME_FIRST"
    RETURN_OR_DISCOUNT = "RETURN_OR_DISCOUNT"
    HEALTHY = "HEALTHY"


class ForecastMethod(StrEnum):
    """Forecasting model selected by adaptive demand selector."""

    HOLT_SEASONAL = "HOLT_SEASONAL"
    EWMA = "EWMA"
    CROSTON = "CROSTON"


@dataclass(frozen=True, slots=True)
class FacilityInput:
    """Facility metadata required by forecasting and MILP optimization."""

    id: int
    code: str
    name: str
    facility_type: str
    latitude: float
    longitude: float
    has_cold_chain: bool
    storage_capacity_units: int


@dataclass(frozen=True, slots=True)
class MedicineInput:
    """Medicine attributes and replenishment constraints."""

    id: int
    code: str
    name: str
    category: str
    unit_label: str
    requires_cold_chain: bool
    criticality_tier: CriticalityTier
    unit_cost: float
    lead_time_days: int
    min_order_qty: int
    min_usable_shelf_life_days: int


@dataclass(frozen=True, slots=True)
class BatchInput:
    """Lot-level inventory batch at a facility."""

    id: int
    facility_id: int
    medicine_id: int
    lot_number: str
    quantity: int
    expiry_date: date
    received_date: date


@dataclass(frozen=True, slots=True)
class ConsumptionPoint:
    """Single historical daily consumption observation."""

    facility_id: int
    medicine_id: int
    date: date
    units_consumed: float


@dataclass(frozen=True, slots=True)
class InTransitTransfer:
    """Approved or in-transit transfer accounted for in pipeline availability."""

    id: int
    source_facility_id: int
    target_facility_id: int
    medicine_id: int
    batch_id: int | None
    quantity: int
    expiry_date: date | None
    arrival_day_offset: int = 1


@dataclass(frozen=True, slots=True)
class SimulationParams:
    """Configurable forecasting and optimization parameters (supports What-If)."""

    horizon_days: int = 30
    demand_multiplier: float = 1.0
    lead_time_delta_days: int = 0
    max_transit_distance_km: float = 250.0
    target_coverage_days: float = 14.0
    donor_safety_days: float = 7.0
    min_transfer_qty: int = 5
    fixed_dispatch_cost: float = 12.0
    transport_cost_per_km_unit: float = 0.02
    reference_date: date | None = None


@dataclass(slots=True)
class DailyForecastPoint:
    """One day in a 30-day FEFO-coupled inventory and demand projection."""

    day_offset: int
    date: date
    predicted_demand: float
    lower_bound: float
    upper_bound: float
    projected_usable_stock: float
    expired_today: float


@dataclass(frozen=True, slots=True)
class ForecastResult:
    """Demand and FEFO-coupled stockout prediction for a (facility, medicine) pair."""

    facility_id: int
    medicine_id: int
    method: ForecastMethod
    daily_demand_mean: float
    demand_std: float
    safety_stock: float
    total_on_hand: int
    incoming_pipeline: int
    outgoing_pipeline: int
    effective_stock: int
    days_until_stockout: float
    projected_stockout_date: date | None
    risk_level: RiskLevel
    demand_spike_pct: float
    daily_curve: tuple[DailyForecastPoint, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class BatchExpiryAssessment:
    """FEFO expiry risk assessment for an individual lot."""

    batch_id: int
    facility_id: int
    medicine_id: int
    lot_number: str
    quantity: int
    expiry_date: date
    days_to_expiry: int
    projected_consumed_before_expiry: float
    at_risk_expiring_units: float
    at_risk_value: float
    action: ExpiryAction


@dataclass(frozen=True, slots=True)
class TransferRecommendation:
    """MILP-optimized integer batch redistribution recommendation."""

    source_facility_id: int
    target_facility_id: int
    medicine_id: int
    batch_id: int
    lot_number: str
    expiry_date: date
    quantity: int
    distance_km: float
    transit_days: int
    transport_cost: float
    expiry_units_saved: int
    expiry_value_saved: float
    donor_coverage_before: float
    donor_coverage_after: float
    target_coverage_before: float
    target_coverage_after: float
    priority_score: float
    rationale: str


@dataclass(frozen=True, slots=True)
class ProcurementRecommendation:
    """Net-of-redistribution replenishment recommendation."""

    facility_id: int
    medicine_id: int
    current_on_hand: int
    net_post_redistribution_stock: int
    reorder_point: float
    target_stock: float
    gross_order_qty: int
    redistribution_offset_qty: int
    recommended_order_qty: int
    estimated_cost: float
    cost_saved_via_redistribution: float
    urgency: RiskLevel
    rationale: str


@dataclass(frozen=True, slots=True)
class CausalExplanation:
    """Structured plain-English causal intelligence report."""

    scope: str
    entity_key: str
    headline: str
    why_happening: str
    affected_facilities: tuple[str, ...]
    recommended_actions: tuple[str, ...]
    quantified_impact: str
    confidence_score: float


@dataclass(frozen=True, slots=True)
class NetworkAnalysisOutput:
    """Complete intelligence snapshot returned by the pure engine."""

    reference_date: date
    forecasts: tuple[ForecastResult, ...]
    expiry_assessments: tuple[BatchExpiryAssessment, ...]
    transfers: tuple[TransferRecommendation, ...]
    procurements: tuple[ProcurementRecommendation, ...]
    explanations: tuple[CausalExplanation, ...]
    solve_time_ms: float
