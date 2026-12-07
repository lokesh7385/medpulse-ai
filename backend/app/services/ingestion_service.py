"""Validated CSV ingestion and formula-injection-safe CSV export."""

from __future__ import annotations

import csv
import io
import json
from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import AuthenticatedUser, assert_facility_scope
from app.engine.schemas import TransferRecommendation
from app.models.models import AuditLog, Facility, InventoryBatch, Medicine
from app.services.intelligence_service import invalidate_intelligence_cache

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_REQUIRED_COLUMNS = {"facility_code", "medicine_code", "lot_number", "quantity", "expiry_date"}


def sanitize_csv_cell(value: object) -> str:
    """Neutralize spreadsheet formula injection payloads on CSV export."""
    text = str(value)
    if text and text[0] in _FORMULA_PREFIXES:
        return "'" + text
    return text


def _assert_safe_lot_number(lot: str) -> str:
    cleaned = lot.strip()
    if not cleaned or len(cleaned) > 64:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="lot_number must be 1..64 characters",
        )
    if cleaned[0] in _FORMULA_PREFIXES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid lot_number prefix (potential formula injection rejected)",
        )
    return cleaned


def import_inventory_csv(
    db: Session,
    raw_bytes: bytes,
    user: AuthenticatedUser,
    settings: Settings,
    reference_date: date,
) -> dict[str, int]:
    """Validate and ingest batch inventory rows from CSV bytes."""
    if len(raw_bytes) > settings.max_csv_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"CSV exceeds maximum allowed size of {settings.max_csv_bytes} bytes",
        )
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Uploaded CSV file is empty",
        )

    try:
        decoded = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="CSV must be UTF-8 encoded",
        ) from exc

    reader = csv.DictReader(io.StringIO(decoded))
    if reader.fieldnames is None or not _REQUIRED_COLUMNS.issubset(set(reader.fieldnames)):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"CSV missing required columns: {sorted(_REQUIRED_COLUMNS)}",
        )

    fac_by_code = {f.code: f for f in db.scalars(select(Facility)).all()}
    med_by_code = {m.code: m for m in db.scalars(select(Medicine)).all()}

    upserted = 0
    for idx, row in enumerate(reader, start=2):
        fac_code = (row.get("facility_code") or "").strip()
        med_code = (row.get("medicine_code") or "").strip()
        fac = fac_by_code.get(fac_code)
        med = med_by_code.get(med_code)
        if fac is None or med is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {idx}: unknown facility_code '{fac_code}' or medicine_code '{med_code}'",
            )

        assert_facility_scope(user, fac.id)
        lot = _assert_safe_lot_number(row.get("lot_number") or "")

        try:
            qty = int((row.get("quantity") or "").strip())
            if qty <= 0:
                raise ValueError("Quantity must be positive")
            exp_date = date.fromisoformat((row.get("expiry_date") or "").strip())
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {idx}: invalid quantity or ISO expiry_date ({exc})",
            ) from exc

        existing = db.scalar(
            select(InventoryBatch).where(
                InventoryBatch.facility_id == fac.id,
                InventoryBatch.medicine_id == med.id,
                InventoryBatch.lot_number == lot,
                InventoryBatch.expiry_date == exp_date,
            )
        )
        if existing is not None:
            existing.quantity += qty
        else:
            db.add(
                InventoryBatch(
                    facility_id=fac.id,
                    medicine_id=med.id,
                    lot_number=lot,
                    quantity=qty,
                    expiry_date=exp_date,
                    received_date=reference_date,
                )
            )
        upserted += 1

    db.add(
        AuditLog(
            actor_username=user.username,
            actor_role=user.role.value,
            action="CSV_INVENTORY_IMPORTED",
            entity_type="InventoryBatch",
            entity_id="bulk",
            details_json=json.dumps({"rows_imported": upserted}),
        )
    )
    db.commit()
    invalidate_intelligence_cache()
    return {"rows_imported": upserted}


def export_recommendations_csv(
    recommendations: tuple[TransferRecommendation, ...],
    fac_names: dict[int, str],
    med_names: dict[int, str],
) -> str:
    """Serialize recommended transfers to CSV with formula-injection neutralization."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "source_facility",
            "target_facility",
            "medicine",
            "lot_number",
            "expiry_date",
            "quantity",
            "distance_km",
            "transit_days",
            "expiry_units_saved",
            "priority_score",
            "rationale",
        ]
    )
    for r in recommendations:
        writer.writerow(
            [
                sanitize_csv_cell(fac_names.get(r.source_facility_id, r.source_facility_id)),
                sanitize_csv_cell(fac_names.get(r.target_facility_id, r.target_facility_id)),
                sanitize_csv_cell(med_names.get(r.medicine_id, r.medicine_id)),
                sanitize_csv_cell(r.lot_number),
                sanitize_csv_cell(r.expiry_date.isoformat()),
                r.quantity,
                r.distance_km,
                r.transit_days,
                r.expiry_units_saved,
                r.priority_score,
                sanitize_csv_cell(r.rationale),
            ]
        )
    return buf.getvalue()
