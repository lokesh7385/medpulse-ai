"""Workspace-isolated database seeding (demo sandbox vs real user data)."""

from __future__ import annotations

import json
import random
from datetime import date, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.security import UserRole, hash_password
from app.models.models import (
    AuditLog,
    ConsumptionRecord,
    Facility,
    InventoryBatch,
    Medicine,
    ProcurementOrder,
    SystemState,
    TransferProposal,
    User,
)

DEFAULT_REF_DATE = date(2026, 12, 7)

# The 3 non-admin demo personas operate strictly inside the "demo" workspace.
# Admin and any newly registered users operate in the "real" workspace.
DEMO_PERSONA_USERNAMES: frozenset[str] = frozenset({"coordinator", "pharmacist_a", "viewer"})

DEMO_CREDENTIALS: tuple[dict[str, object], ...] = (
    {
        "username": "coordinator",
        "full_name": "Dr. Maya Lin (Regional Coordinator)",
        "role": UserRole.SUPPLY_COORDINATOR.value,
        "workspace": "demo",
        "facility_code": None,
        "password": "medpulse-coord",
    },
    {
        "username": "pharmacist_a",
        "full_name": "Raj Patel (Facility A Pharmacist)",
        "role": UserRole.PHARMACIST.value,
        "workspace": "demo",
        "facility_code": "FAC-A",
        "password": "medpulse-pharm",
    },
    {
        "username": "viewer",
        "full_name": "Public Auditor (Read-Only)",
        "role": UserRole.VIEWER.value,
        "workspace": "demo",
        "facility_code": None,
        "password": "medpulse-view",
    },
    {
        "username": "admin",
        "full_name": "Elena Vance (System Admin — Real Data)",
        "role": UserRole.ADMIN.value,
        "workspace": "real",
        "facility_code": None,
        "password": "medpulse-admin",
    },
)


def clear_workspace_data(db: Session, workspace: str) -> None:
    """Delete domain records belonging only to the target workspace (preserving other workspaces)."""
    db.execute(delete(AuditLog).where(AuditLog.workspace == workspace))
    db.execute(delete(ProcurementOrder).where(ProcurementOrder.workspace == workspace))
    db.execute(delete(TransferProposal).where(TransferProposal.workspace == workspace))
    db.execute(delete(ConsumptionRecord).where(ConsumptionRecord.workspace == workspace))
    db.execute(delete(InventoryBatch).where(InventoryBatch.workspace == workspace))
    db.execute(update(User).where(User.workspace == workspace).values(facility_id=None))
    db.execute(delete(Medicine).where(Medicine.workspace == workspace))
    db.execute(delete(Facility).where(Facility.workspace == workspace))
    db.execute(delete(SystemState).where(SystemState.workspace == workspace))
    db.flush()


def _upsert_seed_users(db: Session, first_demo_facility_id: int) -> None:
    for item in DEMO_CREDENTIALS:
        uname = str(item["username"])
        fac_id = first_demo_facility_id if item["facility_code"] is not None else None
        existing = db.scalar(select(User).where(User.username == uname))
        if existing is None:
            db.add(
                User(
                    username=uname,
                    full_name=str(item["full_name"]),
                    role=str(item["role"]),
                    workspace=str(item["workspace"]),
                    facility_id=fac_id,
                    password_hash=hash_password(str(item["password"])),
                )
            )
        else:
            existing.facility_id = fac_id
            existing.workspace = str(item["workspace"])


def _add_daily_series(
    db: Session,
    workspace: str,
    fac_id: int,
    med_id: int,
    ref_date: date,
    days: int,
    base_rate: float,
    recent_boost: float = 1.0,
    rng: random.Random | None = None,
) -> None:
    for i in range(days):
        d = ref_date - timedelta(days=days - i)
        dow_factor = 1.08 if d.weekday() < 5 else 0.84
        surge = recent_boost if (days - i) <= 7 else 1.0
        jitter = rng.uniform(0.90, 1.10) if rng is not None else 1.0
        qty = round(max(0.0, base_rate * dow_factor * surge * jitter), 2)
        db.add(
            ConsumptionRecord(
                workspace=workspace,
                facility_id=fac_id,
                medicine_id=med_id,
                date=d,
                units_consumed=qty,
            )
        )


def _seed_benchmark_abc(db: Session, ref_date: date) -> None:
    ws = "demo"
    fac_a = Facility(
        workspace=ws,
        code="FAC-A",
        name="Facility A — Community Hospital",
        facility_type="HOSPITAL",
        latitude=12.9716,
        longitude=77.5946,
        has_cold_chain=True,
        storage_capacity_units=500,
    )
    fac_b = Facility(
        workspace=ws,
        code="FAC-B",
        name="Facility B — Regional Medical Center",
        facility_type="HOSPITAL",
        latitude=13.0358,
        longitude=77.5970,
        has_cold_chain=True,
        storage_capacity_units=600,
    )
    fac_c = Facility(
        workspace=ws,
        code="FAC-C",
        name="Facility C — Metro Health Hub",
        facility_type="DEPOT",
        latitude=12.9352,
        longitude=77.6245,
        has_cold_chain=True,
        storage_capacity_units=700,
    )
    db.add_all([fac_a, fac_b, fac_c])
    db.flush()

    med_x = Medicine(
        workspace=ws,
        code="MED-X",
        name="Medicine X (Ceftriaxone 1g IV)",
        category="Antibiotic",
        unit_label="vials",
        requires_cold_chain=False,
        criticality_tier="VITAL",
        unit_cost=18.50,
        lead_time_days=6,
        min_order_qty=20,
        min_usable_shelf_life_days=5,
    )
    med_y = Medicine(
        workspace=ws,
        code="MED-Y",
        name="Medicine Y (Insulin Glargine)",
        category="Endocrine",
        unit_label="pens",
        requires_cold_chain=True,
        criticality_tier="VITAL",
        unit_cost=24.00,
        lead_time_days=5,
        min_order_qty=15,
        min_usable_shelf_life_days=5,
    )
    med_z = Medicine(
        workspace=ws,
        code="MED-Z",
        name="Medicine Z (Amoxicillin 500mg)",
        category="Antibiotic",
        unit_label="packs",
        requires_cold_chain=False,
        criticality_tier="ESSENTIAL",
        unit_cost=8.00,
        lead_time_days=5,
        min_order_qty=20,
        min_usable_shelf_life_days=5,
    )
    db.add_all([med_x, med_y, med_z])
    db.flush()

    batches = [
        InventoryBatch(
            workspace=ws,
            facility_id=fac_a.id,
            medicine_id=med_x.id,
            lot_number="AX-101",
            quantity=5,
            expiry_date=ref_date + timedelta(days=45),
            received_date=ref_date - timedelta(days=15),
        ),
        InventoryBatch(
            workspace=ws,
            facility_id=fac_b.id,
            medicine_id=med_x.id,
            lot_number="BX-204",
            quantity=45,
            expiry_date=ref_date + timedelta(days=20),
            received_date=ref_date - timedelta(days=40),
        ),
        InventoryBatch(
            workspace=ws,
            facility_id=fac_b.id,
            medicine_id=med_x.id,
            lot_number="BX-309",
            quantity=55,
            expiry_date=ref_date + timedelta(days=140),
            received_date=ref_date - timedelta(days=10),
        ),
        InventoryBatch(
            workspace=ws,
            facility_id=fac_c.id,
            medicine_id=med_x.id,
            lot_number="CX-110",
            quantity=20,
            expiry_date=ref_date + timedelta(days=90),
            received_date=ref_date - timedelta(days=12),
        ),
        InventoryBatch(
            workspace=ws,
            facility_id=fac_a.id,
            medicine_id=med_y.id,
            lot_number="AY-401",
            quantity=50,
            expiry_date=ref_date + timedelta(days=24),
            received_date=ref_date - timedelta(days=30),
        ),
        InventoryBatch(
            workspace=ws,
            facility_id=fac_a.id,
            medicine_id=med_y.id,
            lot_number="AY-402",
            quantity=30,
            expiry_date=ref_date + timedelta(days=110),
            received_date=ref_date - timedelta(days=5),
        ),
        InventoryBatch(
            workspace=ws,
            facility_id=fac_b.id,
            medicine_id=med_y.id,
            lot_number="BY-115",
            quantity=10,
            expiry_date=ref_date + timedelta(days=75),
            received_date=ref_date - timedelta(days=10),
        ),
        InventoryBatch(
            workspace=ws,
            facility_id=fac_c.id,
            medicine_id=med_y.id,
            lot_number="CY-212",
            quantity=15,
            expiry_date=ref_date + timedelta(days=80),
            received_date=ref_date - timedelta(days=10),
        ),
        InventoryBatch(
            workspace=ws,
            facility_id=fac_a.id,
            medicine_id=med_z.id,
            lot_number="AZ-501",
            quantity=20,
            expiry_date=ref_date + timedelta(days=85),
            received_date=ref_date - timedelta(days=10),
        ),
        InventoryBatch(
            workspace=ws,
            facility_id=fac_b.id,
            medicine_id=med_z.id,
            lot_number="BZ-502",
            quantity=15,
            expiry_date=ref_date + timedelta(days=90),
            received_date=ref_date - timedelta(days=10),
        ),
        InventoryBatch(
            workspace=ws,
            facility_id=fac_c.id,
            medicine_id=med_z.id,
            lot_number="CZ-601",
            quantity=65,
            expiry_date=ref_date + timedelta(days=22),
            received_date=ref_date - timedelta(days=35),
        ),
        InventoryBatch(
            workspace=ws,
            facility_id=fac_c.id,
            medicine_id=med_z.id,
            lot_number="CZ-602",
            quantity=55,
            expiry_date=ref_date + timedelta(days=150),
            received_date=ref_date - timedelta(days=8),
        ),
    ]
    db.add_all(batches)

    _add_daily_series(db, ws, fac_a.id, med_x.id, ref_date, 30, 1.15, recent_boost=1.18)
    _add_daily_series(db, ws, fac_b.id, med_x.id, ref_date, 30, 1.40, recent_boost=1.0)
    _add_daily_series(db, ws, fac_c.id, med_x.id, ref_date, 30, 1.00, recent_boost=1.0)

    _add_daily_series(db, ws, fac_a.id, med_y.id, ref_date, 30, 1.50, recent_boost=1.0)
    _add_daily_series(db, ws, fac_b.id, med_y.id, ref_date, 30, 2.40, recent_boost=1.12)
    _add_daily_series(db, ws, fac_c.id, med_y.id, ref_date, 30, 1.60, recent_boost=1.0)

    _add_daily_series(db, ws, fac_a.id, med_z.id, ref_date, 30, 2.60, recent_boost=1.0)
    _add_daily_series(db, ws, fac_b.id, med_z.id, ref_date, 30, 3.10, recent_boost=1.15)
    _add_daily_series(db, ws, fac_c.id, med_z.id, ref_date, 30, 1.80, recent_boost=1.0)

    _upsert_seed_users(db, fac_a.id)
    db.add(SystemState(workspace=ws, active_scenario="benchmark_abc", reference_date=ref_date))
    db.add(
        AuditLog(
            workspace=ws,
            actor_username="system",
            actor_role="ADMIN",
            action="SCENARIO_INITIALIZED",
            entity_type="SystemState",
            entity_id="benchmark_abc",
            details_json=json.dumps({"scenario": "benchmark_abc", "facilities": 3, "medicines": 3}),
        )
    )


def _seed_regional_network(db: Session, ref_date: date) -> None:
    ws = "demo"
    rng = random.Random(2026)
    facility_specs = [
        ("FAC-01", "Central Trauma & ICU", "HOSPITAL", 12.9716, 77.5946, True, 2500),
        ("FAC-02", "North Regional Depot", "DEPOT", 13.0827, 77.5877, True, 5000),
        ("FAC-03", "East General Hospital", "HOSPITAL", 12.9810, 77.7050, True, 2200),
        ("FAC-04", "South Pediatric Center", "HOSPITAL", 12.9050, 77.5850, True, 1800),
        ("FAC-05", "West Community Clinic", "CLINIC", 12.9650, 77.4950, False, 900),
        ("FAC-06", "Lakeside Rural Health", "CLINIC", 13.1150, 77.6650, False, 750),
        ("FAC-07", "Valley Care Polyclinic", "CLINIC", 12.8450, 77.6550, True, 1100),
        ("FAC-08", "Metro Maternal Hospital", "HOSPITAL", 13.0120, 77.5350, True, 1900),
    ]
    facs: list[Facility] = []
    for code, name, ftype, lat, lon, cold, cap in facility_specs:
        f = Facility(
            workspace=ws,
            code=code,
            name=name,
            facility_type=ftype,
            latitude=lat,
            longitude=lon,
            has_cold_chain=cold,
            storage_capacity_units=cap,
        )
        facs.append(f)
    db.add_all(facs)
    db.flush()

    med_specs = [
        ("CEF-1G", "Ceftriaxone 1g IV", "Antibiotic", "vials", False, "VITAL", 18.5, 6, 20, 5),
        ("INS-GL", "Insulin Glargine 100U", "Endocrine", "pens", True, "VITAL", 26.0, 5, 15, 7),
        ("EPI-01", "Epinephrine 1mg/mL", "Emergency", "ampoules", False, "VITAL", 14.0, 4, 20, 5),
        ("OXY-10", "Oxytocin 10 IU", "Maternal", "ampoules", True, "VITAL", 9.5, 5, 25, 7),
        ("VAN-50", "Vancomycin 500mg IV", "Antibiotic", "vials", False, "VITAL", 32.0, 7, 10, 5),
        ("HEP-5K", "Heparin 5000 IU", "Cardiology", "vials", False, "ESSENTIAL", 16.0, 5, 20, 5),
        ("AMX-50", "Amoxicillin 500mg", "Antibiotic", "packs", False, "ESSENTIAL", 7.5, 4, 30, 5),
        ("PCM-IV", "Paracetamol 1g IV", "Analgesic", "bottles", False, "ESSENTIAL", 6.0, 4, 30, 5),
        ("AZI-50", "Azithromycin 500mg", "Antibiotic", "packs", False, "ESSENTIAL", 11.0, 5, 20, 5),
        ("OND-04", "Ondansetron 4mg/2mL", "Supportive", "ampoules", False, "STANDARD", 4.5, 4, 25, 5),
        ("ORS-PK", "Oral Rehydration Salts", "Hydration", "sachets", False, "STANDARD", 1.5, 3, 50, 7),
        ("RIF-30", "Rifampicin 300mg", "Antimicrobial", "packs", False, "ESSENTIAL", 12.5, 6, 20, 5),
    ]
    meds: list[Medicine] = []
    for code, name, cat, unit, cold, tier, cost, lead, moq, shelf in med_specs:
        m = Medicine(
            workspace=ws,
            code=code,
            name=name,
            category=cat,
            unit_label=unit,
            requires_cold_chain=cold,
            criticality_tier=tier,
            unit_cost=cost,
            lead_time_days=lead,
            min_order_qty=moq,
            min_usable_shelf_life_days=shelf,
        )
        meds.append(m)
    db.add_all(meds)
    db.flush()

    lot_seq = 100
    for f_idx, fac in enumerate(facs):
        for m_idx, med in enumerate(meds):
            if med.requires_cold_chain and not fac.has_cold_chain:
                continue
            pattern = (f_idx * 3 + m_idx) % 6
            base_rate = 1.8 + ((f_idx + m_idx) % 4) * 0.9
            if pattern == 0:
                qty_main = max(4, int(base_rate * 3.2))
                db.add(
                    InventoryBatch(
                        workspace=ws,
                        facility_id=fac.id,
                        medicine_id=med.id,
                        lot_number=f"RN-{lot_seq}",
                        quantity=qty_main,
                        expiry_date=ref_date + timedelta(days=50),
                        received_date=ref_date - timedelta(days=12),
                    )
                )
                lot_seq += 1
                _add_daily_series(db, ws, fac.id, med.id, ref_date, 30, base_rate, recent_boost=1.32, rng=rng)
            elif pattern in (1, 2) or fac.facility_type == "DEPOT":
                exp_qty = int(base_rate * 26)
                fresh_qty = int(base_rate * 22)
                db.add(
                    InventoryBatch(
                        workspace=ws,
                        facility_id=fac.id,
                        medicine_id=med.id,
                        lot_number=f"RN-{lot_seq}-EXP",
                        quantity=exp_qty,
                        expiry_date=ref_date + timedelta(days=19 + (m_idx % 8)),
                        received_date=ref_date - timedelta(days=45),
                    )
                )
                lot_seq += 1
                db.add(
                    InventoryBatch(
                        workspace=ws,
                        facility_id=fac.id,
                        medicine_id=med.id,
                        lot_number=f"RN-{lot_seq}",
                        quantity=fresh_qty,
                        expiry_date=ref_date + timedelta(days=135),
                        received_date=ref_date - timedelta(days=7),
                    )
                )
                lot_seq += 1
                _add_daily_series(db, ws, fac.id, med.id, ref_date, 30, base_rate * 0.85, rng=rng)
            else:
                db.add(
                    InventoryBatch(
                        workspace=ws,
                        facility_id=fac.id,
                        medicine_id=med.id,
                        lot_number=f"RN-{lot_seq}",
                        quantity=int(base_rate * 15),
                        expiry_date=ref_date + timedelta(days=95),
                        received_date=ref_date - timedelta(days=10),
                    )
                )
                lot_seq += 1
                _add_daily_series(db, ws, fac.id, med.id, ref_date, 30, base_rate, rng=rng)

    _upsert_seed_users(db, facs[0].id)
    db.add(SystemState(workspace=ws, active_scenario="regional_network", reference_date=ref_date))
    db.add(
        AuditLog(
            workspace=ws,
            actor_username="system",
            actor_role="ADMIN",
            action="SCENARIO_INITIALIZED",
            entity_type="SystemState",
            entity_id="regional_network",
            details_json=json.dumps({"scenario": "regional_network", "facilities": 8, "medicines": 12}),
        )
    )


def seed_scenario(db: Session, scenario: str = "benchmark_abc", ref_date: date = DEFAULT_REF_DATE) -> str:
    """Reset demo workspace and seed the requested benchmark or regional scenario."""
    if scenario not in ("benchmark_abc", "regional_network"):
        raise ValueError(f"Unknown scenario '{scenario}'")

    clear_workspace_data(db, "demo")
    if scenario == "benchmark_abc":
        _seed_benchmark_abc(db, ref_date)
    else:
        _seed_regional_network(db, ref_date)
    db.commit()
    return scenario


def ensure_real_workspace_state(db: Session, ref_date: date = DEFAULT_REF_DATE) -> SystemState:
    """Ensure the real-data workspace SystemState row exists (empty of fake inventory)."""
    row = db.scalar(select(SystemState).where(SystemState.workspace == "real"))
    if row is None:
        row = SystemState(workspace="real", active_scenario="real_data", reference_date=ref_date)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def ensure_seeded(db: Session) -> None:
    """Initialize demo workspace with benchmark_abc and empty real-data workspace on startup."""
    demo_state = db.scalar(select(SystemState).where(SystemState.workspace == "demo"))
    if demo_state is None:
        seed_scenario(db, scenario="benchmark_abc", ref_date=DEFAULT_REF_DATE)
    ensure_real_workspace_state(db, ref_date=DEFAULT_REF_DATE)
