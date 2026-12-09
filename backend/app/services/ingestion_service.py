"""Workspace-isolated CSV ingestion (batches & consumption) and formula-safe CSV export."""

from __future__ import annotations

import csv
import io
import json
import math
from datetime import date, timedelta

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import AuthenticatedUser, assert_facility_scope
from app.engine.schemas import TransferRecommendation
from app.models.models import (
    AuditLog,
    ConsumptionRecord,
    Facility,
    InventoryBatch,
    Medicine,
)
from app.services.intelligence_service import invalidate_intelligence_cache

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_REQUIRED_BATCH_COLS = {"facility_code", "medicine_code", "lot_number", "quantity", "expiry_date"}
_REQUIRED_CONS_COLS = {"facility_code", "medicine_code", "date", "units_consumed"}


def sanitize_csv_cell(value: object) -> str:
    """Neutralize spreadsheet formula injection payloads on CSV export."""
    text = str(value)
    if text and text[0] in _FORMULA_PREFIXES:
        return "'" + text
    return text


def _assert_safe_text(raw: str, field_name: str, max_len: int = 64) -> str:
    cleaned = raw.strip()
    if not cleaned or len(cleaned) > max_len:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{field_name} must be 1..{max_len} characters",
        )
    if cleaned[0] in _FORMULA_PREFIXES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid {field_name} prefix (potential formula injection rejected)",
        )
    return cleaned


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("true", "1", "yes", "y")


def _parse_float(raw: str | None, default: float, min_val: float | None = None) -> float:
    if raw is None or not raw.strip():
        return default
    val = float(raw.strip())
    if not math.isfinite(val):
        raise ValueError("Value must be finite")
    if min_val is not None and val < min_val:
        raise ValueError(f"Value {val} below minimum {min_val}")
    return val


def _parse_int(raw: str | None, default: int, min_val: int = 1) -> int:
    if raw is None or not raw.strip():
        return default
    val = int(raw.strip())
    if val < min_val:
        raise ValueError(f"Value {val} below minimum {min_val}")
    return val


def _decode_csv_reader(raw_bytes: bytes, settings: Settings, required_cols: set[str]) -> csv.DictReader[str]:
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
    if reader.fieldnames is None or not required_cols.issubset(set(reader.fieldnames)):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"CSV missing required columns: {sorted(required_cols)}",
        )
    return reader


def _get_or_create_real_facility(
    db: Session,
    workspace: str,
    fac_by_code: dict[str, Facility],
    fac_code: str,
    row: dict[str, str | None],
    idx: int,
) -> Facility:
    existing = fac_by_code.get(fac_code)
    if existing is not None:
        return existing
    if workspace != "real":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Row {idx}: unknown facility_code '{fac_code}'",
        )

    safe_code = _assert_safe_text(fac_code, "facility_code", 32)
    raw_name = (row.get("facility_name") or "").strip() or safe_code
    name = _assert_safe_text(raw_name, "facility_name", 120)
    offset = len(fac_by_code) * 0.04
    try:
        lat = _parse_float(row.get("latitude"), 12.97 + offset)
        lon = _parse_float(row.get("longitude"), 77.59 + offset)
        cap = _parse_int(row.get("storage_capacity_units"), 1000, min_val=1)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Row {idx}: invalid facility metadata ({exc})",
        ) from exc

    fac = Facility(
        workspace=workspace,
        code=safe_code,
        name=name,
        facility_type=(row.get("facility_type") or "HOSPITAL").strip().upper()[:32] or "HOSPITAL",
        latitude=lat,
        longitude=lon,
        has_cold_chain=_parse_bool(row.get("has_cold_chain"), True),
        storage_capacity_units=cap,
    )
    db.add(fac)
    db.flush()
    fac_by_code[safe_code] = fac
    return fac


def _get_or_create_real_medicine(
    db: Session,
    workspace: str,
    med_by_code: dict[str, Medicine],
    med_code: str,
    row: dict[str, str | None],
    idx: int,
) -> Medicine:
    existing = med_by_code.get(med_code)
    if existing is not None:
        return existing
    if workspace != "real":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Row {idx}: unknown medicine_code '{med_code}'",
        )

    safe_code = _assert_safe_text(med_code, "medicine_code", 32)
    raw_name = (row.get("medicine_name") or "").strip() or safe_code
    name = _assert_safe_text(raw_name, "medicine_name", 120)
    tier = (row.get("criticality_tier") or "ESSENTIAL").strip().upper()
    if tier not in ("VITAL", "ESSENTIAL", "STANDARD"):
        tier = "ESSENTIAL"

    try:
        unit_cost = _parse_float(row.get("unit_cost"), 12.0, min_val=0.01)
        lead_time = _parse_int(row.get("lead_time_days"), 5, min_val=1)
        moq = _parse_int(row.get("min_order_qty"), 10, min_val=1)
        shelf = _parse_int(row.get("min_usable_shelf_life_days"), 5, min_val=1)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Row {idx}: invalid medicine metadata ({exc})",
        ) from exc

    med = Medicine(
        workspace=workspace,
        code=safe_code,
        name=name,
        category=(row.get("category") or "General").strip()[:64] or "General",
        unit_label=(row.get("unit_label") or "units").strip()[:32] or "units",
        requires_cold_chain=_parse_bool(row.get("requires_cold_chain"), False),
        criticality_tier=tier,
        unit_cost=unit_cost,
        lead_time_days=lead_time,
        min_order_qty=moq,
        min_usable_shelf_life_days=shelf,
    )
    db.add(med)
    db.flush()
    med_by_code[safe_code] = med
    return med


def import_inventory_csv(
    db: Session,
    raw_bytes: bytes,
    user: AuthenticatedUser,
    settings: Settings,
    reference_date: date,
) -> dict[str, int]:
    """Validate and ingest batch inventory rows into `user.workspace`."""
    reader = _decode_csv_reader(raw_bytes, settings, _REQUIRED_BATCH_COLS)
    ws = user.workspace

    fac_by_code = {f.code: f for f in db.scalars(select(Facility).where(Facility.workspace == ws)).all()}
    med_by_code = {m.code: m for m in db.scalars(select(Medicine).where(Medicine.workspace == ws)).all()}

    upserted = 0
    seeded_consumption = 0
    for idx, row in enumerate(reader, start=2):
        fac_code = (row.get("facility_code") or "").strip()
        med_code = (row.get("medicine_code") or "").strip()
        fac = _get_or_create_real_facility(db, ws, fac_by_code, fac_code, row, idx)
        med = _get_or_create_real_medicine(db, ws, med_by_code, med_code, row, idx)

        assert_facility_scope(user, fac.id)
        lot = _assert_safe_text(row.get("lot_number") or "", "lot_number", 64)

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
                InventoryBatch.workspace == ws,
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
                    workspace=ws,
                    facility_id=fac.id,
                    medicine_id=med.id,
                    lot_number=lot,
                    quantity=qty,
                    expiry_date=exp_date,
                    received_date=reference_date,
                )
            )
        upserted += 1

        # Optional convenience column: daily_consumption lets a single real-data CSV seed 14d baseline demand
        raw_daily = (row.get("daily_consumption") or "").strip()
        if ws == "real" and raw_daily:
            try:
                rate = float(raw_daily)
                if not math.isfinite(rate) or rate < 0:
                    raise ValueError("daily_consumption must be finite and >= 0")
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Row {idx}: invalid daily_consumption ({exc})",
                ) from exc
            has_hist = db.scalar(
                select(ConsumptionRecord.id)
                .where(
                    ConsumptionRecord.workspace == ws,
                    ConsumptionRecord.facility_id == fac.id,
                    ConsumptionRecord.medicine_id == med.id,
                )
                .limit(1)
            )
            if has_hist is None:
                for d_off in range(1, 15):
                    db.add(
                        ConsumptionRecord(
                            workspace=ws,
                            facility_id=fac.id,
                            medicine_id=med.id,
                            date=reference_date - timedelta(days=d_off),
                            units_consumed=rate,
                        )
                    )
                seeded_consumption += 1

    db.add(
        AuditLog(
            workspace=ws,
            actor_username=user.username,
            actor_role=user.role.value,
            action="CSV_INVENTORY_IMPORTED",
            entity_type="InventoryBatch",
            entity_id="bulk",
            details_json=json.dumps({"rows_imported": upserted, "daily_rates_seeded": seeded_consumption}),
        )
    )
    db.commit()
    invalidate_intelligence_cache()
    return {"rows_imported": upserted}


def import_consumption_csv(
    db: Session,
    raw_bytes: bytes,
    user: AuthenticatedUser,
    settings: Settings,
) -> dict[str, int]:
    """Validate and ingest historical daily consumption rows into `user.workspace`."""
    reader = _decode_csv_reader(raw_bytes, settings, _REQUIRED_CONS_COLS)
    ws = user.workspace

    fac_by_code = {f.code: f for f in db.scalars(select(Facility).where(Facility.workspace == ws)).all()}
    med_by_code = {m.code: m for m in db.scalars(select(Medicine).where(Medicine.workspace == ws)).all()}

    imported = 0
    for idx, row in enumerate(reader, start=2):
        fac_code = (row.get("facility_code") or "").strip()
        med_code = (row.get("medicine_code") or "").strip()
        fac = _get_or_create_real_facility(db, ws, fac_by_code, fac_code, row, idx)
        med = _get_or_create_real_medicine(db, ws, med_by_code, med_code, row, idx)
        assert_facility_scope(user, fac.id)

        try:
            obs_date = date.fromisoformat((row.get("date") or "").strip())
            units = float((row.get("units_consumed") or "").strip())
            if not math.isfinite(units) or units < 0.0:
                raise ValueError("units_consumed must be finite and >= 0")
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Row {idx}: invalid date or units_consumed ({exc})",
            ) from exc

        existing = db.scalar(
            select(ConsumptionRecord).where(
                ConsumptionRecord.workspace == ws,
                ConsumptionRecord.facility_id == fac.id,
                ConsumptionRecord.medicine_id == med.id,
                ConsumptionRecord.date == obs_date,
            )
        )
        if existing is not None:
            existing.units_consumed = units
        else:
            db.add(
                ConsumptionRecord(
                    workspace=ws,
                    facility_id=fac.id,
                    medicine_id=med.id,
                    date=obs_date,
                    units_consumed=units,
                )
            )
        imported += 1

    db.add(
        AuditLog(
            workspace=ws,
            actor_username=user.username,
            actor_role=user.role.value,
            action="CSV_CONSUMPTION_IMPORTED",
            entity_type="ConsumptionRecord",
            entity_id="bulk",
            details_json=json.dumps({"rows_imported": imported}),
        )
    )
    db.commit()
    invalidate_intelligence_cache()
    return {"rows_imported": imported}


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
