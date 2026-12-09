"""Translate ORM rows and engine snapshots into stable API response schemas."""

from __future__ import annotations

from app.engine import RiskLevel
from app.models.models import TransferProposal
from app.schemas.api import (
    BatchDTO,
    CausalExplanationDTO,
    ExpiryAssessmentDTO,
    FacilityDTO,
    ForecastSummaryDTO,
    MedicineDTO,
    NetworkKpisDTO,
    ProcurementRecommendationDTO,
    SnapshotResponseDTO,
    TransferProposalDTO,
    TransferRecommendationDTO,
)
from app.services.intelligence_service import CachedSnapshot


def to_transfer_dto(row: TransferProposal) -> TransferProposalDTO:
    return TransferProposalDTO.model_validate(row)


def snapshot_to_dto(snap: CachedSnapshot) -> SnapshotResponseDTO:
    analysis = snap.analysis
    return SnapshotResponseDTO(
        workspace=snap.workspace,
        scenario=snap.scenario,
        reference_date=snap.reference_date,
        kpis=NetworkKpisDTO(
            critical_shortages=sum(1 for f in analysis.forecasts if f.risk_level == RiskLevel.CRITICAL),
            high_risk_shortages=sum(1 for f in analysis.forecasts if f.risk_level == RiskLevel.HIGH),
            recommended_transfers=len(analysis.transfers),
            expiring_units_rescued=sum(t.expiry_units_saved for t in analysis.transfers),
            expiring_value_rescued=round(sum(t.expiry_value_saved for t in analysis.transfers), 2),
            procurement_savings=round(sum(p.cost_saved_via_redistribution for p in analysis.procurements), 2),
            total_net_procurement_cost=round(sum(p.estimated_cost for p in analysis.procurements), 2),
            solve_time_ms=analysis.solve_time_ms,
        ),
        facilities=[FacilityDTO.model_validate(f) for f in snap.facilities],
        medicines=[MedicineDTO.model_validate(m) for m in snap.medicines],
        batches=[BatchDTO.model_validate(b) for b in snap.batches if b.quantity > 0],
        forecasts=[ForecastSummaryDTO.model_validate(f) for f in analysis.forecasts],
        expiry_assessments=[ExpiryAssessmentDTO.model_validate(e) for e in analysis.expiry_assessments],
        transfers=[TransferRecommendationDTO.model_validate(t) for t in analysis.transfers],
        procurements=[ProcurementRecommendationDTO.model_validate(p) for p in analysis.procurements],
        explanations=[CausalExplanationDTO.model_validate(x) for x in analysis.explanations],
    )
