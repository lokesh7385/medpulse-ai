"""SQLAlchemy ORM models with workspace isolation, integrity checks, and composite indexes."""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class SystemState(Base):
    """Per-workspace scenario state tracking active dataset and simulation anchor date."""

    __tablename__ = "system_state"

    workspace: Mapped[str] = mapped_column(String(32), primary_key=True)
    active_scenario: Mapped[str] = mapped_column(String(64), nullable=False)
    reference_date: Mapped[date] = mapped_column(Date, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class User(Base):
    """Authenticated user account with role, workspace isolation, and optional facility scope."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    workspace: Mapped[str] = mapped_column(String(32), nullable=False, default="real", index=True)
    facility_id: Mapped[int | None] = mapped_column(ForeignKey("facilities.id"), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)


class Facility(Base):
    """Healthcare facility node in a workspace supply network."""

    __tablename__ = "facilities"
    __table_args__ = (
        UniqueConstraint("workspace", "code", name="uq_facility_ws_code"),
        Index("ix_facility_ws", "workspace"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace: Mapped[str] = mapped_column(String(32), nullable=False, default="demo")
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    facility_type: Mapped[str] = mapped_column(String(32), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    has_cold_chain: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    storage_capacity_units: Mapped[int] = mapped_column(Integer, nullable=False)


class Medicine(Base):
    """Medicine catalog entry with clinical criticality and supply parameters."""

    __tablename__ = "medicines"
    __table_args__ = (
        UniqueConstraint("workspace", "code", name="uq_medicine_ws_code"),
        Index("ix_medicine_ws", "workspace"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace: Mapped[str] = mapped_column(String(32), nullable=False, default="demo")
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    unit_label: Mapped[str] = mapped_column(String(32), nullable=False)
    requires_cold_chain: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    criticality_tier: Mapped[str] = mapped_column(String(24), nullable=False)
    unit_cost: Mapped[float] = mapped_column(Float, nullable=False)
    lead_time_days: Mapped[int] = mapped_column(Integer, nullable=False)
    min_order_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    min_usable_shelf_life_days: Mapped[int] = mapped_column(Integer, nullable=False)


class InventoryBatch(Base):
    """Lot-tracked inventory batch with DB-level non-negative quantity check."""

    __tablename__ = "inventory_batches"
    __table_args__ = (
        CheckConstraint("quantity >= 0", name="ck_inventory_batches_qty_nonneg"),
        Index("ix_batch_ws_fac_med_exp", "workspace", "facility_id", "medicine_id", "expiry_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace: Mapped[str] = mapped_column(String(32), nullable=False, default="demo")
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), nullable=False)
    lot_number: Mapped[str] = mapped_column(String(64), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    received_date: Mapped[date] = mapped_column(Date, nullable=False)


class ConsumptionRecord(Base):
    """Daily medicine consumption record."""

    __tablename__ = "consumption_records"
    __table_args__ = (Index("ix_cons_ws_fac_med_date", "workspace", "facility_id", "medicine_id", "date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace: Mapped[str] = mapped_column(String(32), nullable=False, default="demo")
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    units_consumed: Mapped[float] = mapped_column(Float, nullable=False)


class TransferProposal(Base):
    """Inter-facility stock transfer lifecycle record."""

    __tablename__ = "transfer_proposals"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_transfer_qty_pos"),
        Index("ix_transfer_ws_status", "workspace", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace: Mapped[str] = mapped_column(String(32), nullable=False, default="demo")
    source_facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False)
    target_facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), nullable=False)
    batch_id: Mapped[int] = mapped_column(ForeignKey("inventory_batches.id"), nullable=False)
    lot_number: Mapped[str] = mapped_column(String(64), nullable=False)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PROPOSED")
    distance_km: Mapped[float] = mapped_column(Float, nullable=False)
    transit_days: Mapped[int] = mapped_column(Integer, nullable=False)
    transport_cost: Mapped[float] = mapped_column(Float, nullable=False)
    expiry_units_saved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProcurementOrder(Base):
    """Recorded replenishment purchase order."""

    __tablename__ = "procurement_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace: Mapped[str] = mapped_column(String(32), nullable=False, default="demo", index=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), nullable=False)
    recommended_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    estimated_cost: Mapped[float] = mapped_column(Float, nullable=False)
    urgency: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="APPROVED")
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    approved_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class AuditLog(Base):
    """Immutable append-only operational & security audit trail."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace: Mapped[str] = mapped_column(String(32), nullable=False, default="demo", index=True)
    actor_username: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(48), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    details_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
