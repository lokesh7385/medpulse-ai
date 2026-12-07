"""FastAPI v1 REST endpoints for MedPulse AI."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import (
    AuthenticatedUser,
    UserRole,
    assert_facility_scope,
    clear_session_cookie,
    create_access_token,
    get_current_user,
    hash_password,
    require_roles,
    set_session_cookie,
    verify_password,
)
from app.db.database import get_db
from app.db.seed import (
    DEFAULT_REF_DATE,
    DEMO_CREDENTIALS,
    clear_workspace_data,
    ensure_real_workspace_state,
    seed_scenario,
)
from app.engine import OfflineCopilot, RiskLevel
from app.models.models import (
    AuditLog,
    ConsumptionRecord,
    Facility,
    InventoryBatch,
    Medicine,
    ProcurementOrder,
    TransferProposal,
    User,
)
from app.schemas.api import (
    ApproveProcurementRequest,
    ApproveTransferRequest,
    AuditLogDTO,
    BatchDTO,
    CausalExplanationDTO,
    CopilotAnswerDTO,
    CopilotQuestionRequest,
    CreateBatchRequest,
    CreateConsumptionRequest,
    CreateFacilityRequest,
    CreateMedicineRequest,
    DailyForecastPointDTO,
    DemoPersona,
    ExpiryAssessmentDTO,
    FacilityDTO,
    ForecastDetailDTO,
    ForecastSummaryDTO,
    LoginRequest,
    MedicineDTO,
    NetworkKpisDTO,
    ProcurementOrderDTO,
    ProcurementRecommendationDTO,
    ProposeTransferRequest,
    RegisterRequest,
    RejectTransferRequest,
    ScenarioSwitchRequest,
    SnapshotResponseDTO,
    TransferProposalDTO,
    TransferRecommendationDTO,
    UserResponse,
)
from app.services.ingestion_service import (
    export_recommendations_csv,
    import_consumption_csv,
    import_inventory_csv,
)
from app.services.intelligence_service import (
    CachedSnapshot,
    get_network_snapshot,
    invalidate_intelligence_cache,
)
from app.services.transfer_service import (
    approve_procurement_order,
    approve_recommendation_directly,
    approve_transfer,
    propose_transfer,
    reject_transfer,
)

router = APIRouter(prefix="/api/v1")

_RESERVED_USERNAMES = frozenset({"coordinator", "pharmacist_a", "viewer", "admin", "system"})


def _require_real_workspace(user: AuthenticatedUser) -> None:
    if user.workspace != "real":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Real-data workspace access requires Admin or a registered user account",
        )


def _to_transfer_dto(row: TransferProposal) -> TransferProposalDTO:
    return TransferProposalDTO(
        id=row.id,
        source_facility_id=row.source_facility_id,
        target_facility_id=row.target_facility_id,
        medicine_id=row.medicine_id,
        batch_id=row.batch_id,
        lot_number=row.lot_number,
        expiry_date=row.expiry_date,
        quantity=row.quantity,
        status=row.status,
        distance_km=row.distance_km,
        transit_days=row.transit_days,
        transport_cost=row.transport_cost,
        expiry_units_saved=row.expiry_units_saved,
        rationale=row.rationale,
        created_by=row.created_by,
        reviewed_by=row.reviewed_by,
        created_at=row.created_at,
        reviewed_at=row.reviewed_at,
    )


def _snapshot_to_dto(snap: CachedSnapshot) -> SnapshotResponseDTO:
    an = snap.analysis
    critical_cnt = sum(1 for f in an.forecasts if f.risk_level == RiskLevel.CRITICAL)
    high_cnt = sum(1 for f in an.forecasts if f.risk_level == RiskLevel.HIGH)
    rescued_units = sum(t.expiry_units_saved for t in an.transfers)
    rescued_val = round(sum(t.expiry_value_saved for t in an.transfers), 2)
    proc_saved = round(sum(p.cost_saved_via_redistribution for p in an.procurements), 2)
    proc_cost = round(sum(p.estimated_cost for p in an.procurements), 2)

    return SnapshotResponseDTO(
        workspace=snap.workspace,
        scenario=snap.scenario,
        reference_date=snap.reference_date,
        kpis=NetworkKpisDTO(
            critical_shortages=critical_cnt,
            high_risk_shortages=high_cnt,
            recommended_transfers=len(an.transfers),
            expiring_units_rescued=rescued_units,
            expiring_value_rescued=rescued_val,
            procurement_savings=proc_saved,
            total_net_procurement_cost=proc_cost,
            solve_time_ms=an.solve_time_ms,
        ),
        facilities=[
            FacilityDTO(
                id=f.id,
                code=f.code,
                name=f.name,
                facility_type=f.facility_type,
                latitude=f.latitude,
                longitude=f.longitude,
                has_cold_chain=f.has_cold_chain,
                storage_capacity_units=f.storage_capacity_units,
            )
            for f in snap.facilities
        ],
        medicines=[
            MedicineDTO(
                id=m.id,
                code=m.code,
                name=m.name,
                category=m.category,
                unit_label=m.unit_label,
                requires_cold_chain=m.requires_cold_chain,
                criticality_tier=m.criticality_tier.value,
                unit_cost=m.unit_cost,
                lead_time_days=m.lead_time_days,
                min_order_qty=m.min_order_qty,
                min_usable_shelf_life_days=m.min_usable_shelf_life_days,
            )
            for m in snap.medicines
        ],
        batches=[
            BatchDTO(
                id=b.id,
                facility_id=b.facility_id,
                medicine_id=b.medicine_id,
                lot_number=b.lot_number,
                quantity=b.quantity,
                expiry_date=b.expiry_date,
                received_date=b.received_date,
            )
            for b in snap.batches
            if b.quantity > 0
        ],
        forecasts=[
            ForecastSummaryDTO(
                facility_id=f.facility_id,
                medicine_id=f.medicine_id,
                method=f.method.value,
                daily_demand_mean=f.daily_demand_mean,
                demand_std=f.demand_std,
                safety_stock=f.safety_stock,
                total_on_hand=f.total_on_hand,
                incoming_pipeline=f.incoming_pipeline,
                outgoing_pipeline=f.outgoing_pipeline,
                effective_stock=f.effective_stock,
                days_until_stockout=f.days_until_stockout,
                projected_stockout_date=f.projected_stockout_date,
                risk_level=f.risk_level.value,
                demand_spike_pct=f.demand_spike_pct,
            )
            for f in an.forecasts
        ],
        expiry_assessments=[
            ExpiryAssessmentDTO(
                batch_id=e.batch_id,
                facility_id=e.facility_id,
                medicine_id=e.medicine_id,
                lot_number=e.lot_number,
                quantity=e.quantity,
                expiry_date=e.expiry_date,
                days_to_expiry=e.days_to_expiry,
                projected_consumed_before_expiry=e.projected_consumed_before_expiry,
                at_risk_expiring_units=e.at_risk_expiring_units,
                at_risk_value=e.at_risk_value,
                action=e.action.value,
            )
            for e in an.expiry_assessments
        ],
        transfers=[
            TransferRecommendationDTO(
                source_facility_id=t.source_facility_id,
                target_facility_id=t.target_facility_id,
                medicine_id=t.medicine_id,
                batch_id=t.batch_id,
                lot_number=t.lot_number,
                expiry_date=t.expiry_date,
                quantity=t.quantity,
                distance_km=t.distance_km,
                transit_days=t.transit_days,
                transport_cost=t.transport_cost,
                expiry_units_saved=t.expiry_units_saved,
                expiry_value_saved=t.expiry_value_saved,
                donor_coverage_before=t.donor_coverage_before,
                donor_coverage_after=t.donor_coverage_after,
                target_coverage_before=t.target_coverage_before,
                target_coverage_after=t.target_coverage_after,
                priority_score=t.priority_score,
                rationale=t.rationale,
            )
            for t in an.transfers
        ],
        procurements=[
            ProcurementRecommendationDTO(
                facility_id=p.facility_id,
                medicine_id=p.medicine_id,
                current_on_hand=p.current_on_hand,
                net_post_redistribution_stock=p.net_post_redistribution_stock,
                reorder_point=p.reorder_point,
                target_stock=p.target_stock,
                gross_order_qty=p.gross_order_qty,
                redistribution_offset_qty=p.redistribution_offset_qty,
                recommended_order_qty=p.recommended_order_qty,
                estimated_cost=p.estimated_cost,
                cost_saved_via_redistribution=p.cost_saved_via_redistribution,
                urgency=p.urgency.value,
                rationale=p.rationale,
            )
            for p in an.procurements
        ],
        explanations=[
            CausalExplanationDTO(
                scope=x.scope,
                entity_key=x.entity_key,
                headline=x.headline,
                why_happening=x.why_happening,
                affected_facilities=list(x.affected_facilities),
                recommended_actions=list(x.recommended_actions),
                quantified_impact=x.quantified_impact,
                confidence_score=x.confidence_score,
            )
            for x in an.explanations
        ],
    )


@router.get("/health")
def health(settings: Settings = Depends(get_settings)) -> dict[str, object]:
    return {"status": "ok", "demo_mode": settings.enable_demo_mode}


@router.post("/auth/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UserResponse:
    uname = payload.username.strip()
    if uname.lower() in _RESERVED_USERNAMES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username is reserved; please choose another username",
        )
    existing = db.scalar(select(User).where(User.username == uname))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already exists",
        )

    ensure_real_workspace_state(db, ref_date=DEFAULT_REF_DATE)
    user_row = User(
        username=uname,
        full_name=payload.full_name.strip(),
        role=UserRole.SUPPLY_COORDINATOR.value,
        workspace="real",
        facility_id=None,
        password_hash=hash_password(payload.password),
    )
    db.add(user_row)
    db.add(
        AuditLog(
            workspace="real",
            actor_username=uname,
            actor_role=UserRole.SUPPLY_COORDINATOR.value,
            action="USER_REGISTERED",
            entity_type="User",
            entity_id=uname,
            details_json=json.dumps({"workspace": "real"}),
        )
    )
    db.commit()

    auth_user = AuthenticatedUser(
        username=user_row.username,
        role=UserRole.SUPPLY_COORDINATOR,
        facility_id=None,
        workspace="real",
    )
    token = create_access_token(auth_user, settings)
    set_session_cookie(response, token, settings)
    return UserResponse(
        username=user_row.username,
        full_name=user_row.full_name,
        role=user_row.role,
        workspace="real",
        facility_id=None,
    )


@router.post("/auth/login", response_model=UserResponse)
def login(
    payload: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UserResponse:
    user_row = db.scalar(select(User).where(User.username == payload.username))
    if user_row is None or not verify_password(payload.password, user_row.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )
    auth_user = AuthenticatedUser(
        username=user_row.username,
        role=UserRole(user_row.role),
        facility_id=user_row.facility_id,
        workspace=user_row.workspace,
    )
    token = create_access_token(auth_user, settings)
    set_session_cookie(response, token, settings)
    return UserResponse(
        username=user_row.username,
        full_name=user_row.full_name,
        role=user_row.role,
        workspace=user_row.workspace,
        facility_id=user_row.facility_id,
    )


@router.post("/auth/logout")
def logout(response: Response, settings: Settings = Depends(get_settings)) -> dict[str, str]:
    clear_session_cookie(response, settings)
    return {"status": "logged_out"}


@router.get("/auth/me", response_model=UserResponse)
def me(
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserResponse:
    row = db.scalar(select(User).where(User.username == user.username))
    full_name = row.full_name if row is not None else user.username
    return UserResponse(
        username=user.username,
        full_name=full_name,
        role=user.role.value,
        workspace=user.workspace,
        facility_id=user.facility_id,
    )


@router.get("/auth/demo-personas", response_model=list[DemoPersona])
def demo_personas(settings: Settings = Depends(get_settings)) -> list[DemoPersona]:
    if not settings.enable_demo_mode:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Demo mode disabled")
    return [
        DemoPersona(
            username=str(item["username"]),
            full_name=str(item["full_name"]),
            role=str(item["role"]),
            workspace=str(item["workspace"]),
            password=str(item["password"]),
        )
        for item in DEMO_CREDENTIALS
    ]


@router.get("/intelligence/snapshot", response_model=SnapshotResponseDTO)
def intelligence_snapshot(
    response: Response,
    horizon_days: int = Query(default=30, ge=7, le=60),
    demand_multiplier: float = Query(default=1.0, ge=0.2, le=5.0),
    lead_time_delta_days: int = Query(default=0, ge=-5, le=30),
    max_transit_distance_km: float = Query(default=250.0, ge=10.0, le=2000.0),
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> SnapshotResponseDTO:
    snap, cache_hit = get_network_snapshot(
        db=db,
        workspace=user.workspace,
        horizon_days=horizon_days,
        demand_multiplier=demand_multiplier,
        lead_time_delta_days=lead_time_delta_days,
        max_transit_distance_km=max_transit_distance_km,
    )
    response.headers["X-Solve-Time-Ms"] = f"{snap.analysis.solve_time_ms:.2f}"
    response.headers["X-Cache-Hit"] = "true" if cache_hit else "false"
    return _snapshot_to_dto(snap)


@router.get("/intelligence/forecast/{facility_id}/{medicine_id}", response_model=ForecastDetailDTO)
def forecast_detail(
    facility_id: int,
    medicine_id: int,
    response: Response,
    demand_multiplier: float = Query(default=1.0, ge=0.2, le=5.0),
    lead_time_delta_days: int = Query(default=0, ge=-5, le=30),
    max_transit_distance_km: float = Query(default=250.0, ge=10.0, le=2000.0),
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> ForecastDetailDTO:
    snap, cache_hit = get_network_snapshot(
        db=db,
        workspace=user.workspace,
        demand_multiplier=demand_multiplier,
        lead_time_delta_days=lead_time_delta_days,
        max_transit_distance_km=max_transit_distance_km,
    )
    response.headers["X-Solve-Time-Ms"] = f"{snap.analysis.solve_time_ms:.2f}"
    response.headers["X-Cache-Hit"] = "true" if cache_hit else "false"

    match = next(
        (f for f in snap.analysis.forecasts if f.facility_id == facility_id and f.medicine_id == medicine_id),
        None,
    )
    if match is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Forecast pair not found")

    batches = [
        BatchDTO(
            id=b.id,
            facility_id=b.facility_id,
            medicine_id=b.medicine_id,
            lot_number=b.lot_number,
            quantity=b.quantity,
            expiry_date=b.expiry_date,
            received_date=b.received_date,
        )
        for b in snap.batches
        if b.facility_id == facility_id and b.medicine_id == medicine_id and b.quantity > 0
    ]
    return ForecastDetailDTO(
        forecast=ForecastSummaryDTO(
            facility_id=match.facility_id,
            medicine_id=match.medicine_id,
            method=match.method.value,
            daily_demand_mean=match.daily_demand_mean,
            demand_std=match.demand_std,
            safety_stock=match.safety_stock,
            total_on_hand=match.total_on_hand,
            incoming_pipeline=match.incoming_pipeline,
            outgoing_pipeline=match.outgoing_pipeline,
            effective_stock=match.effective_stock,
            days_until_stockout=match.days_until_stockout,
            projected_stockout_date=match.projected_stockout_date,
            risk_level=match.risk_level.value,
            demand_spike_pct=match.demand_spike_pct,
        ),
        daily_curve=[
            DailyForecastPointDTO(
                day_offset=pt.day_offset,
                date=pt.date,
                predicted_demand=round(pt.predicted_demand, 3),
                lower_bound=round(pt.lower_bound, 3),
                upper_bound=round(pt.upper_bound, 3),
                projected_usable_stock=round(pt.projected_usable_stock, 3),
                expired_today=round(pt.expired_today, 3),
            )
            for pt in match.daily_curve
        ],
        batches=batches,
    )


@router.post("/intelligence/copilot", response_model=CopilotAnswerDTO)
def copilot_qa(
    payload: CopilotQuestionRequest,
    response: Response,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> CopilotAnswerDTO:
    snap, _ = get_network_snapshot(
        db=db,
        workspace=user.workspace,
        demand_multiplier=payload.demand_multiplier,
        lead_time_delta_days=payload.lead_time_delta_days,
        max_transit_distance_km=payload.max_transit_distance_km,
    )
    response.headers["X-Solve-Time-Ms"] = f"{snap.analysis.solve_time_ms:.2f}"
    ans = OfflineCopilot().answer(payload.question, snap.analysis, list(snap.facilities), list(snap.medicines))
    return CopilotAnswerDTO(
        answer=str(ans["answer"]),
        evidence=[str(e) for e in ans["evidence"]],  # type: ignore[attr-defined]
        mode=str(ans["mode"]),
    )


@router.get("/transfers", response_model=list[TransferProposalDTO])
def list_transfers(
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> list[TransferProposalDTO]:
    rows = db.scalars(
        select(TransferProposal)
        .where(TransferProposal.workspace == user.workspace)
        .order_by(desc(TransferProposal.created_at))
    ).all()
    return [_to_transfer_dto(r) for r in rows]


@router.post("/transfers/propose", response_model=TransferProposalDTO, status_code=status.HTTP_201_CREATED)
def api_propose_transfer(
    payload: ProposeTransferRequest,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(
        require_roles(UserRole.ADMIN, UserRole.SUPPLY_COORDINATOR, UserRole.PHARMACIST)
    ),
) -> TransferProposalDTO:
    row = propose_transfer(
        db=db,
        user=user,
        source_facility_id=payload.source_facility_id,
        target_facility_id=payload.target_facility_id,
        medicine_id=payload.medicine_id,
        batch_id=payload.batch_id,
        quantity=payload.quantity,
        rationale=payload.rationale,
        expiry_units_saved=payload.expiry_units_saved,
    )
    return _to_transfer_dto(row)


@router.post("/transfers/{transfer_id}/approve", response_model=TransferProposalDTO)
def api_approve_transfer(
    transfer_id: int,
    payload: ApproveTransferRequest | None = None,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.SUPPLY_COORDINATOR)),
) -> TransferProposalDTO:
    exec_now = payload.execute_immediately if payload is not None else True
    row = approve_transfer(db=db, transfer_id=transfer_id, user=user, execute_immediately=exec_now)
    return _to_transfer_dto(row)


@router.post("/transfers/approve-recommendation", response_model=TransferProposalDTO)
def api_approve_recommendation(
    payload: ProposeTransferRequest,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.SUPPLY_COORDINATOR)),
) -> TransferProposalDTO:
    row = approve_recommendation_directly(
        db=db,
        user=user,
        source_facility_id=payload.source_facility_id,
        target_facility_id=payload.target_facility_id,
        medicine_id=payload.medicine_id,
        batch_id=payload.batch_id,
        quantity=payload.quantity,
        rationale=payload.rationale,
        expiry_units_saved=payload.expiry_units_saved,
    )
    return _to_transfer_dto(row)


@router.post("/transfers/{transfer_id}/reject", response_model=TransferProposalDTO)
def api_reject_transfer(
    transfer_id: int,
    payload: RejectTransferRequest,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.SUPPLY_COORDINATOR)),
) -> TransferProposalDTO:
    row = reject_transfer(db=db, transfer_id=transfer_id, user=user, reason=payload.reason)
    return _to_transfer_dto(row)


@router.get("/procurement", response_model=list[ProcurementOrderDTO])
def list_procurement_orders(
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> list[ProcurementOrderDTO]:
    rows = db.scalars(
        select(ProcurementOrder)
        .where(ProcurementOrder.workspace == user.workspace)
        .order_by(desc(ProcurementOrder.created_at))
    ).all()
    return [
        ProcurementOrderDTO(
            id=r.id,
            facility_id=r.facility_id,
            medicine_id=r.medicine_id,
            recommended_qty=r.recommended_qty,
            estimated_cost=r.estimated_cost,
            urgency=r.urgency,
            status=r.status,
            rationale=r.rationale,
            approved_by=r.approved_by,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post("/procurement/approve", response_model=ProcurementOrderDTO, status_code=status.HTTP_201_CREATED)
def api_approve_procurement(
    payload: ApproveProcurementRequest,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.SUPPLY_COORDINATOR)),
) -> ProcurementOrderDTO:
    row = approve_procurement_order(
        db=db,
        user=user,
        facility_id=payload.facility_id,
        medicine_id=payload.medicine_id,
        recommended_qty=payload.recommended_qty,
        estimated_cost=payload.estimated_cost,
        urgency=payload.urgency,
        rationale=payload.rationale,
    )
    return ProcurementOrderDTO(
        id=row.id,
        facility_id=row.facility_id,
        medicine_id=row.medicine_id,
        recommended_qty=row.recommended_qty,
        estimated_cost=row.estimated_cost,
        urgency=row.urgency,
        status=row.status,
        rationale=row.rationale,
        approved_by=row.approved_by,
        created_at=row.created_at,
    )


@router.post("/scenarios/switch")
def api_switch_scenario(
    payload: ScenarioSwitchRequest,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.SUPPLY_COORDINATOR)),
) -> dict[str, str]:
    if user.workspace != "demo":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo scenario presets apply only to demo sandbox accounts",
        )
    scenario = seed_scenario(db, scenario=payload.scenario)
    invalidate_intelligence_cache()
    return {"scenario": scenario}


@router.post("/real/facilities", response_model=FacilityDTO, status_code=status.HTTP_201_CREATED)
def api_create_real_facility(
    payload: CreateFacilityRequest,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.SUPPLY_COORDINATOR)),
) -> FacilityDTO:
    _require_real_workspace(user)
    code = payload.code.strip().upper()
    if db.scalar(select(Facility).where(Facility.workspace == "real", Facility.code == code)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Facility code already exists")
    row = Facility(
        workspace="real",
        code=code,
        name=payload.name.strip(),
        facility_type=payload.facility_type,
        latitude=payload.latitude,
        longitude=payload.longitude,
        has_cold_chain=payload.has_cold_chain,
        storage_capacity_units=payload.storage_capacity_units,
    )
    db.add(row)
    db.flush()
    db.add(
        AuditLog(
            workspace="real",
            actor_username=user.username,
            actor_role=user.role.value,
            action="REAL_FACILITY_CREATED",
            entity_type="Facility",
            entity_id=code,
            details_json=json.dumps({"name": row.name}),
        )
    )
    db.commit()
    db.refresh(row)
    invalidate_intelligence_cache()
    return FacilityDTO(
        id=row.id,
        code=row.code,
        name=row.name,
        facility_type=row.facility_type,
        latitude=row.latitude,
        longitude=row.longitude,
        has_cold_chain=row.has_cold_chain,
        storage_capacity_units=row.storage_capacity_units,
    )


@router.post("/real/medicines", response_model=MedicineDTO, status_code=status.HTTP_201_CREATED)
def api_create_real_medicine(
    payload: CreateMedicineRequest,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.SUPPLY_COORDINATOR)),
) -> MedicineDTO:
    _require_real_workspace(user)
    code = payload.code.strip().upper()
    if db.scalar(select(Medicine).where(Medicine.workspace == "real", Medicine.code == code)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Medicine code already exists")
    row = Medicine(
        workspace="real",
        code=code,
        name=payload.name.strip(),
        category=payload.category.strip(),
        unit_label=payload.unit_label.strip(),
        requires_cold_chain=payload.requires_cold_chain,
        criticality_tier=payload.criticality_tier,
        unit_cost=payload.unit_cost,
        lead_time_days=payload.lead_time_days,
        min_order_qty=payload.min_order_qty,
        min_usable_shelf_life_days=payload.min_usable_shelf_life_days,
    )
    db.add(row)
    db.flush()
    db.add(
        AuditLog(
            workspace="real",
            actor_username=user.username,
            actor_role=user.role.value,
            action="REAL_MEDICINE_CREATED",
            entity_type="Medicine",
            entity_id=code,
            details_json=json.dumps({"name": row.name}),
        )
    )
    db.commit()
    db.refresh(row)
    invalidate_intelligence_cache()
    return MedicineDTO(
        id=row.id,
        code=row.code,
        name=row.name,
        category=row.category,
        unit_label=row.unit_label,
        requires_cold_chain=row.requires_cold_chain,
        criticality_tier=row.criticality_tier,
        unit_cost=row.unit_cost,
        lead_time_days=row.lead_time_days,
        min_order_qty=row.min_order_qty,
        min_usable_shelf_life_days=row.min_usable_shelf_life_days,
    )


@router.post("/real/batches", response_model=BatchDTO, status_code=status.HTTP_201_CREATED)
def api_create_real_batch(
    payload: CreateBatchRequest,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(
        require_roles(UserRole.ADMIN, UserRole.SUPPLY_COORDINATOR, UserRole.PHARMACIST)
    ),
) -> BatchDTO:
    _require_real_workspace(user)
    assert_facility_scope(user, payload.facility_id)
    fac = db.get(Facility, payload.facility_id)
    med = db.get(Medicine, payload.medicine_id)
    if fac is None or med is None or fac.workspace != "real" or med.workspace != "real":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facility or medicine not found")

    snap, _ = get_network_snapshot(db=db, workspace="real")
    row = InventoryBatch(
        workspace="real",
        facility_id=fac.id,
        medicine_id=med.id,
        lot_number=payload.lot_number.strip(),
        quantity=payload.quantity,
        expiry_date=payload.expiry_date,
        received_date=snap.reference_date,
    )
    db.add(row)
    db.flush()
    db.add(
        AuditLog(
            workspace="real",
            actor_username=user.username,
            actor_role=user.role.value,
            action="REAL_BATCH_ADDED",
            entity_type="InventoryBatch",
            entity_id=row.lot_number,
            details_json=json.dumps({"facility": fac.code, "medicine": med.code, "qty": row.quantity}),
        )
    )
    db.commit()
    db.refresh(row)
    invalidate_intelligence_cache()
    return BatchDTO(
        id=row.id,
        facility_id=row.facility_id,
        medicine_id=row.medicine_id,
        lot_number=row.lot_number,
        quantity=row.quantity,
        expiry_date=row.expiry_date,
        received_date=row.received_date,
    )


@router.post("/real/consumption", status_code=status.HTTP_201_CREATED)
def api_create_real_consumption(
    payload: CreateConsumptionRequest,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(
        require_roles(UserRole.ADMIN, UserRole.SUPPLY_COORDINATOR, UserRole.PHARMACIST)
    ),
) -> dict[str, str]:
    _require_real_workspace(user)
    assert_facility_scope(user, payload.facility_id)
    fac = db.get(Facility, payload.facility_id)
    med = db.get(Medicine, payload.medicine_id)
    if fac is None or med is None or fac.workspace != "real" or med.workspace != "real":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facility or medicine not found")

    existing = db.scalar(
        select(ConsumptionRecord).where(
            ConsumptionRecord.workspace == "real",
            ConsumptionRecord.facility_id == fac.id,
            ConsumptionRecord.medicine_id == med.id,
            ConsumptionRecord.date == payload.date,
        )
    )
    if existing is not None:
        existing.units_consumed = payload.units_consumed
    else:
        db.add(
            ConsumptionRecord(
                workspace="real",
                facility_id=fac.id,
                medicine_id=med.id,
                date=payload.date,
                units_consumed=payload.units_consumed,
            )
        )
    db.commit()
    invalidate_intelligence_cache()
    return {"status": "recorded"}


@router.post("/real/reset")
def api_reset_real_workspace(
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN, UserRole.SUPPLY_COORDINATOR)),
) -> dict[str, str]:
    _require_real_workspace(user)
    clear_workspace_data(db, "real")
    ensure_real_workspace_state(db, ref_date=DEFAULT_REF_DATE)
    db.add(
        AuditLog(
            workspace="real",
            actor_username=user.username,
            actor_role=user.role.value,
            action="REAL_WORKSPACE_CLEARED",
            entity_type="SystemState",
            entity_id="real",
            details_json=json.dumps({"cleared_by": user.username}),
        )
    )
    db.commit()
    invalidate_intelligence_cache()
    return {"status": "cleared"}


@router.post("/ingestion/csv")
async def api_import_csv(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(
        require_roles(UserRole.ADMIN, UserRole.SUPPLY_COORDINATOR, UserRole.PHARMACIST)
    ),
    settings: Settings = Depends(get_settings),
) -> dict[str, int]:
    raw = await file.read(settings.max_csv_bytes + 1)
    snap, _ = get_network_snapshot(db=db, workspace=user.workspace)
    return import_inventory_csv(
        db=db,
        raw_bytes=raw,
        user=user,
        settings=settings,
        reference_date=snap.reference_date,
    )


@router.post("/ingestion/consumption-csv")
async def api_import_consumption_csv(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(
        require_roles(UserRole.ADMIN, UserRole.SUPPLY_COORDINATOR, UserRole.PHARMACIST)
    ),
    settings: Settings = Depends(get_settings),
) -> dict[str, int]:
    raw = await file.read(settings.max_csv_bytes + 1)
    return import_consumption_csv(db=db, raw_bytes=raw, user=user, settings=settings)


@router.get("/ingestion/templates/batches.csv", response_class=PlainTextResponse)
def api_template_batches_csv() -> PlainTextResponse:
    sample = (
        "facility_code,facility_name,latitude,longitude,has_cold_chain,storage_capacity_units,"
        "medicine_code,medicine_name,unit_label,unit_cost,lead_time_days,criticality_tier,"
        "requires_cold_chain,lot_number,quantity,expiry_date,daily_consumption\n"
        "HOSP-1,City General Hospital,12.9716,77.5946,true,1000,"
        "CEF-1G,Ceftriaxone 1g IV,vials,18.50,5,VITAL,false,LOT-101,8,2027-01-20,2.5\n"
        "HOSP-2,North Medical Center,13.0358,77.5970,true,1200,"
        "CEF-1G,Ceftriaxone 1g IV,vials,18.50,5,VITAL,false,LOT-204,90,2026-12-28,1.5\n"
    )
    return PlainTextResponse(
        content=sample,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="medpulse-batches-template.csv"'},
    )


@router.get("/ingestion/templates/consumption.csv", response_class=PlainTextResponse)
def api_template_consumption_csv() -> PlainTextResponse:
    sample = (
        "facility_code,medicine_code,date,units_consumed\n"
        "HOSP-1,CEF-1G,2026-12-01,2.5\n"
        "HOSP-1,CEF-1G,2026-12-02,2.8\n"
        "HOSP-2,CEF-1G,2026-12-01,1.4\n"
        "HOSP-2,CEF-1G,2026-12-02,1.6\n"
    )
    return PlainTextResponse(
        content=sample,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="medpulse-consumption-template.csv"'},
    )


@router.get("/ingestion/export/transfers.csv", response_class=PlainTextResponse)
def api_export_transfers_csv(
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> PlainTextResponse:
    snap, _ = get_network_snapshot(db=db, workspace=user.workspace)
    fac_names = {f.id: f.name for f in snap.facilities}
    med_names = {m.id: m.name for m in snap.medicines}
    csv_body = export_recommendations_csv(snap.analysis.transfers, fac_names, med_names)
    return PlainTextResponse(
        content=csv_body,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="medpulse-transfers.csv"'},
    )


@router.get("/audit-logs", response_model=list[AuditLogDTO])
def list_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> list[AuditLogDTO]:
    rows = db.scalars(
        select(AuditLog).where(AuditLog.workspace == user.workspace).order_by(desc(AuditLog.id)).limit(limit)
    ).all()
    return [
        AuditLogDTO(
            id=r.id,
            actor_username=r.actor_username,
            actor_role=r.actor_role,
            action=r.action,
            entity_type=r.entity_type,
            entity_id=r.entity_id,
            details_json=r.details_json,
            created_at=r.created_at,
        )
        for r in rows
    ]
