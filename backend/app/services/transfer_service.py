"""Workspace-isolated atomic transfer lifecycle and procurement persistence."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, cast

from fastapi import HTTPException, status
from sqlalchemy import CursorResult, select, text, update
from sqlalchemy.orm import Session

from app.core.security import AuthenticatedUser, assert_facility_scope
from app.engine.geo import estimate_transit_days, haversine_km
from app.models.models import (
    AuditLog,
    Facility,
    InventoryBatch,
    Medicine,
    ProcurementOrder,
    TransferProposal,
)
from app.services.intelligence_service import invalidate_intelligence_cache


def _begin_write_tx(db: Session) -> None:
    """Acquire SQLite IMMEDIATE write lock when supported to serialize concurrent stock moves."""
    if db.bind is not None and db.bind.dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))


def _record_audit(
    db: Session,
    user: AuthenticatedUser,
    action: str,
    entity_type: str,
    entity_id: str,
    details: dict[str, object],
) -> None:
    db.add(
        AuditLog(
            workspace=user.workspace,
            actor_username=user.username,
            actor_role=user.role.value,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details_json=json.dumps(details),
        )
    )


def _credit_recipient_batch(
    db: Session,
    workspace: str,
    target_facility_id: int,
    donor_batch: InventoryBatch,
    quantity: int,
) -> None:
    existing = db.scalar(
        select(InventoryBatch).where(
            InventoryBatch.workspace == workspace,
            InventoryBatch.facility_id == target_facility_id,
            InventoryBatch.medicine_id == donor_batch.medicine_id,
            InventoryBatch.lot_number == donor_batch.lot_number,
            InventoryBatch.expiry_date == donor_batch.expiry_date,
        )
    )
    if existing is not None:
        db.execute(
            update(InventoryBatch)
            .where(InventoryBatch.id == existing.id)
            .values(quantity=InventoryBatch.quantity + quantity)
        )
    else:
        db.add(
            InventoryBatch(
                workspace=workspace,
                facility_id=target_facility_id,
                medicine_id=donor_batch.medicine_id,
                lot_number=donor_batch.lot_number,
                quantity=quantity,
                expiry_date=donor_batch.expiry_date,
                received_date=donor_batch.received_date,
            )
        )


def propose_transfer(
    db: Session,
    user: AuthenticatedUser,
    source_facility_id: int,
    target_facility_id: int,
    medicine_id: int,
    batch_id: int,
    quantity: int,
    rationale: str,
    expiry_units_saved: int = 0,
) -> TransferProposal:
    """Create a pending transfer proposal scoped strictly to `user.workspace`."""
    if source_facility_id == target_facility_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Source and target facility must differ",
        )
    assert_facility_scope(user, source_facility_id)

    src = db.get(Facility, source_facility_id)
    dst = db.get(Facility, target_facility_id)
    med = db.get(Medicine, medicine_id)
    batch = db.get(InventoryBatch, batch_id)
    if (
        src is None
        or dst is None
        or med is None
        or batch is None
        or src.workspace != user.workspace
        or dst.workspace != user.workspace
        or med.workspace != user.workspace
        or batch.workspace != user.workspace
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referenced entity not found")

    if batch.facility_id != source_facility_id or batch.medicine_id != medicine_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Batch does not belong to specified source facility and medicine",
        )
    if med.requires_cold_chain and not dst.has_cold_chain:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Target facility lacks cold-chain storage required by this medicine",
        )
    if batch.quantity < quantity:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Requested {quantity} units exceeds batch availability ({batch.quantity})",
        )

    dist_km = round(haversine_km(src.latitude, src.longitude, dst.latitude, dst.longitude), 1)
    transit_days = estimate_transit_days(dist_km)
    t_cost = round(0.02 * dist_km * quantity + 12.0, 2)

    proposal = TransferProposal(
        workspace=user.workspace,
        source_facility_id=source_facility_id,
        target_facility_id=target_facility_id,
        medicine_id=medicine_id,
        batch_id=batch_id,
        lot_number=batch.lot_number,
        expiry_date=batch.expiry_date,
        quantity=quantity,
        status="PROPOSED",
        distance_km=dist_km,
        transit_days=transit_days,
        transport_cost=t_cost,
        expiry_units_saved=expiry_units_saved,
        rationale=rationale,
        created_by=user.username,
    )
    db.add(proposal)
    db.flush()
    _record_audit(
        db,
        user,
        "TRANSFER_PROPOSED",
        "TransferProposal",
        str(proposal.id),
        {
            "source_facility_id": source_facility_id,
            "target_facility_id": target_facility_id,
            "batch_id": batch_id,
            "lot_number": batch.lot_number,
            "quantity": quantity,
        },
    )
    db.commit()
    db.refresh(proposal)
    invalidate_intelligence_cache()
    return proposal


def approve_transfer(
    db: Session,
    transfer_id: int,
    user: AuthenticatedUser,
    execute_immediately: bool = True,
) -> TransferProposal:
    """Atomically approve and deduct donor stock inside `user.workspace`."""
    now = datetime.now(UTC)
    target_status = "COMPLETED" if execute_immediately else "APPROVED"

    try:
        _begin_write_tx(db)
        proposal = db.get(TransferProposal, transfer_id)
        if proposal is None or proposal.workspace != user.workspace:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transfer proposal not found")

        claim = cast(
            CursorResult[Any],
            db.execute(
                update(TransferProposal)
                .where(
                    TransferProposal.id == transfer_id,
                    TransferProposal.workspace == user.workspace,
                    TransferProposal.status == "PROPOSED",
                )
                .values(status=target_status, reviewed_by=user.username, reviewed_at=now)
            ),
        )
        if claim.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Transfer proposal already reviewed or modified concurrently",
            )

        deduct = cast(
            CursorResult[Any],
            db.execute(
                update(InventoryBatch)
                .where(
                    InventoryBatch.id == proposal.batch_id,
                    InventoryBatch.workspace == user.workspace,
                    InventoryBatch.quantity >= proposal.quantity,
                )
                .values(quantity=InventoryBatch.quantity - proposal.quantity)
            ),
        )
        if deduct.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Insufficient stock in donor batch due to concurrent modification",
            )

        donor_batch = db.get(InventoryBatch, proposal.batch_id)
        if donor_batch is None or donor_batch.workspace != user.workspace:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Donor batch missing")

        if execute_immediately:
            _credit_recipient_batch(
                db, user.workspace, proposal.target_facility_id, donor_batch, proposal.quantity
            )

        _record_audit(
            db,
            user,
            f"TRANSFER_{target_status}",
            "TransferProposal",
            str(transfer_id),
            {
                "batch_id": proposal.batch_id,
                "lot_number": proposal.lot_number,
                "quantity": proposal.quantity,
                "source_facility_id": proposal.source_facility_id,
                "target_facility_id": proposal.target_facility_id,
            },
        )
        db.commit()
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Concurrent inventory conflict prevented transfer execution",
        ) from exc

    db.refresh(proposal)
    invalidate_intelligence_cache()
    return proposal


def approve_recommendation_directly(
    db: Session,
    user: AuthenticatedUser,
    source_facility_id: int,
    target_facility_id: int,
    medicine_id: int,
    batch_id: int,
    quantity: int,
    rationale: str,
    expiry_units_saved: int = 0,
) -> TransferProposal:
    """Create and atomically execute an AI transfer recommendation in one step."""
    proposal = propose_transfer(
        db=db,
        user=user,
        source_facility_id=source_facility_id,
        target_facility_id=target_facility_id,
        medicine_id=medicine_id,
        batch_id=batch_id,
        quantity=quantity,
        rationale=rationale,
        expiry_units_saved=expiry_units_saved,
    )
    return approve_transfer(db=db, transfer_id=proposal.id, user=user, execute_immediately=True)


def reject_transfer(
    db: Session,
    transfer_id: int,
    user: AuthenticatedUser,
    reason: str,
) -> TransferProposal:
    """Reject a pending transfer proposal inside `user.workspace`."""
    now = datetime.now(UTC)
    _begin_write_tx(db)
    proposal = db.get(TransferProposal, transfer_id)
    if proposal is None or proposal.workspace != user.workspace:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transfer proposal not found")

    res = cast(
        CursorResult[Any],
        db.execute(
            update(TransferProposal)
            .where(
                TransferProposal.id == transfer_id,
                TransferProposal.workspace == user.workspace,
                TransferProposal.status == "PROPOSED",
            )
            .values(status="REJECTED", reviewed_by=user.username, reviewed_at=now)
        ),
    )
    if res.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Transfer proposal already reviewed",
        )

    _record_audit(
        db,
        user,
        "TRANSFER_REJECTED",
        "TransferProposal",
        str(transfer_id),
        {"reason": reason, "quantity": proposal.quantity},
    )
    db.commit()
    db.refresh(proposal)
    invalidate_intelligence_cache()
    return proposal


def approve_procurement_order(
    db: Session,
    user: AuthenticatedUser,
    facility_id: int,
    medicine_id: int,
    recommended_qty: int,
    estimated_cost: float,
    urgency: str,
    rationale: str,
) -> ProcurementOrder:
    """Persist an approved net procurement purchase order inside `user.workspace`."""
    fac = db.get(Facility, facility_id)
    med = db.get(Medicine, medicine_id)
    if fac is None or med is None or fac.workspace != user.workspace or med.workspace != user.workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facility or medicine not found")

    order = ProcurementOrder(
        workspace=user.workspace,
        facility_id=facility_id,
        medicine_id=medicine_id,
        recommended_qty=recommended_qty,
        estimated_cost=estimated_cost,
        urgency=urgency,
        status="APPROVED",
        rationale=rationale,
        approved_by=user.username,
    )
    db.add(order)
    db.flush()
    _record_audit(
        db,
        user,
        "PROCUREMENT_APPROVED",
        "ProcurementOrder",
        str(order.id),
        {"facility_id": facility_id, "medicine_id": medicine_id, "qty": recommended_qty, "cost": estimated_cost},
    )
    db.commit()
    db.refresh(order)
    return order
