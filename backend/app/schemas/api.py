"""Pydantic v2 API request and response schemas."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=4, max_length=128)


class UserResponse(BaseModel):
    username: str
    full_name: str
    role: str
    facility_id: int | None


class DemoPersona(BaseModel):
    username: str
    full_name: str
    role: str
    password: str


class FacilityDTO(BaseModel):
    id: int
    code: str
    name: str
    facility_type: str
    latitude: float
    longitude: float
    has_cold_chain: bool
    storage_capacity_units: int


class MedicineDTO(BaseModel):
    id: int
    code: str
    name: str
    category: str
    unit_label: str
    requires_cold_chain: bool
    criticality_tier: str
    unit_cost: float
    lead_time_days: int
    min_order_qty: int
    min_usable_shelf_life_days: int


class BatchDTO(BaseModel):
    id: int
    facility_id: int
    medicine_id: int
    lot_number: str
    quantity: int
    expiry_date: date
    received_date: date


class ForecastSummaryDTO(BaseModel):
    facility_id: int
    medicine_id: int
    method: str
    daily_demand_mean: float
    demand_std: float
    safety_stock: float
    total_on_hand: int
    incoming_pipeline: int
    outgoing_pipeline: int
    effective_stock: int
    days_until_stockout: float
    projected_stockout_date: date | None
    risk_level: str
    demand_spike_pct: float


class DailyForecastPointDTO(BaseModel):
    day_offset: int
    date: date
    predicted_demand: float
    lower_bound: float
    upper_bound: float
    projected_usable_stock: float
    expired_today: float


class ForecastDetailDTO(BaseModel):
    forecast: ForecastSummaryDTO
    daily_curve: list[DailyForecastPointDTO]
    batches: list[BatchDTO]


class ExpiryAssessmentDTO(BaseModel):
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
    action: str


class TransferRecommendationDTO(BaseModel):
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


class ProcurementRecommendationDTO(BaseModel):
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
    urgency: str
    rationale: str


class CausalExplanationDTO(BaseModel):
    scope: str
    entity_key: str
    headline: str
    why_happening: str
    affected_facilities: list[str]
    recommended_actions: list[str]
    quantified_impact: str
    confidence_score: float


class NetworkKpisDTO(BaseModel):
    critical_shortages: int
    high_risk_shortages: int
    recommended_transfers: int
    expiring_units_rescued: int
    expiring_value_rescued: float
    procurement_savings: float
    total_net_procurement_cost: float
    solve_time_ms: float


class SnapshotResponseDTO(BaseModel):
    scenario: str
    reference_date: date
    kpis: NetworkKpisDTO
    facilities: list[FacilityDTO]
    medicines: list[MedicineDTO]
    batches: list[BatchDTO]
    forecasts: list[ForecastSummaryDTO]
    expiry_assessments: list[ExpiryAssessmentDTO]
    transfers: list[TransferRecommendationDTO]
    procurements: list[ProcurementRecommendationDTO]
    explanations: list[CausalExplanationDTO]


class ProposeTransferRequest(BaseModel):
    source_facility_id: int = Field(gt=0)
    target_facility_id: int = Field(gt=0)
    medicine_id: int = Field(gt=0)
    batch_id: int = Field(gt=0)
    quantity: int = Field(gt=0, le=100_000)
    rationale: str = Field(min_length=4, max_length=1000)
    expiry_units_saved: int = Field(default=0, ge=0)


class ApproveTransferRequest(BaseModel):
    execute_immediately: bool = True


class RejectTransferRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class TransferProposalDTO(BaseModel):
    id: int
    source_facility_id: int
    target_facility_id: int
    medicine_id: int
    batch_id: int
    lot_number: str
    expiry_date: date
    quantity: int
    status: str
    distance_km: float
    transit_days: int
    transport_cost: float
    expiry_units_saved: int
    rationale: str
    created_by: str
    reviewed_by: str | None
    created_at: datetime
    reviewed_at: datetime | None


class ApproveProcurementRequest(BaseModel):
    facility_id: int = Field(gt=0)
    medicine_id: int = Field(gt=0)
    recommended_qty: int = Field(gt=0, le=500_000)
    estimated_cost: float = Field(ge=0.0)
    urgency: str = Field(min_length=2, max_length=24)
    rationale: str = Field(min_length=4, max_length=1000)


class ProcurementOrderDTO(BaseModel):
    id: int
    facility_id: int
    medicine_id: int
    recommended_qty: int
    estimated_cost: float
    urgency: str
    status: str
    rationale: str
    approved_by: str
    created_at: datetime


class ScenarioSwitchRequest(BaseModel):
    scenario: str = Field(pattern="^(benchmark_abc|regional_network)$")


class CopilotQuestionRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    demand_multiplier: float = Field(default=1.0, ge=0.2, le=5.0)
    lead_time_delta_days: int = Field(default=0, ge=-5, le=30)
    max_transit_distance_km: float = Field(default=250.0, ge=10.0, le=2000.0)


class CopilotAnswerDTO(BaseModel):
    answer: str
    evidence: list[str]
    mode: str


class AuditLogDTO(BaseModel):
    id: int
    actor_username: str
    actor_role: str
    action: str
    entity_type: str
    entity_id: str
    details_json: str
    created_at: datetime
