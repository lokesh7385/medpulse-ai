"""API, security, RBAC, concurrency race, and CSV sanitization tests for M2."""

from __future__ import annotations

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.core.security import AuthenticatedUser, UserRole, assert_facility_scope, hash_password, verify_password
from app.db.database import Base, build_engine, get_db
from app.db.seed import seed_scenario
from app.main import create_app
from app.models.models import ConsumptionRecord, InventoryBatch, TransferProposal
from app.services.ingestion_service import sanitize_csv_cell
from app.services.intelligence_service import invalidate_intelligence_cache
from app.services.transfer_service import approve_transfer


@pytest.fixture()
def test_env(tmp_path: Path) -> Generator[tuple[TestClient, sessionmaker], None, None]:
    db_file = tmp_path / "test_medpulse.db"
    test_engine = build_engine(f"sqlite:///{db_file}")
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=test_engine)
    with TestSession() as db:
        seed_scenario(db, scenario="benchmark_abc")
    invalidate_intelligence_cache()

    app = create_app()

    def _override_get_db() -> Generator[object, None, None]:
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield client, TestSession

    test_engine.dispose()


def _login(client: TestClient, username: str, password: str) -> None:
    res = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200
    set_cookie = res.headers.get("set-cookie", "")
    assert "HttpOnly" in set_cookie or "httponly" in set_cookie.lower()
    assert "samesite=lax" in set_cookie.lower()


def test_secret_key_fail_fast_outside_dev_mode() -> None:
    with pytest.raises(RuntimeError, match="MEDPULSE_SECRET_KEY"):
        Settings(dev_mode=False, medpulse_secret_key="").resolve_secret_key()


def test_pbkdf2_password_hashing_and_verification() -> None:
    hashed = hash_password("clinical-secret-123")
    assert hashed.startswith("pbkdf2_sha256$600000$")
    assert verify_password("clinical-secret-123", hashed)
    assert not verify_password("wrong-password", hashed)


def test_unassigned_pharmacist_cannot_mutate_any_facility() -> None:
    user = AuthenticatedUser(
        username="unassigned_pharmacist",
        role=UserRole.PHARMACIST,
        facility_id=None,
        workspace="real",
    )
    with pytest.raises(HTTPException) as exc_info:
        assert_facility_scope(user, 1)
    assert exc_info.value.status_code == 403


def test_rate_limited_response_keeps_security_headers() -> None:
    settings = get_settings()
    previous_limit = settings.rate_limit_per_minute
    settings.rate_limit_per_minute = 10
    try:
        client = TestClient(create_app())
        for _ in range(10):
            assert client.get("/api/v1/health").status_code == 200
        response = client.get("/api/v1/health")
    finally:
        settings.rate_limit_per_minute = previous_limit

    assert response.status_code == 429
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Cache-Control"] == "no-store"
    assert "Content-Security-Policy" in response.headers


def test_unauthenticated_rejected_and_security_headers_present(
    test_env: tuple[TestClient, sessionmaker],
) -> None:
    client, _ = test_env
    res = client.get("/api/v1/intelligence/snapshot")
    assert res.status_code == 401
    assert res.headers.get("X-Content-Type-Options") == "nosniff"
    assert res.headers.get("X-Frame-Options") == "DENY"
    assert "Content-Security-Policy" in res.headers
    assert res.headers.get("Cache-Control") == "no-store"


def test_rbac_facility_scoping_and_atomic_transfer_execution(
    test_env: tuple[TestClient, sessionmaker],
) -> None:
    client, TestSession = test_env

    # 1. Viewer cannot propose or switch scenarios
    _login(client, "viewer", "medpulse-view")
    snap = client.get("/api/v1/intelligence/snapshot")
    assert snap.status_code == 200
    assert "X-Solve-Time-Ms" in snap.headers
    assert snap.headers["X-Cache-Hit"] == "false"

    # Second call hits bounded LRU cache
    snap2 = client.get("/api/v1/intelligence/snapshot")
    assert snap2.status_code == 200
    assert snap2.headers["X-Cache-Hit"] == "true"

    data = snap.json()
    x_rec = next(t for t in data["transfers"] if t["target_facility_id"] == 1 and t["medicine_id"] == 1)

    forbidden_prop = client.post(
        "/api/v1/transfers/propose",
        json={
            "source_facility_id": x_rec["source_facility_id"],
            "target_facility_id": x_rec["target_facility_id"],
            "medicine_id": x_rec["medicine_id"],
            "batch_id": x_rec["batch_id"],
            "quantity": x_rec["quantity"],
            "rationale": x_rec["rationale"],
            "expiry_units_saved": x_rec["expiry_units_saved"],
        },
    )
    assert forbidden_prop.status_code == 403

    # 2. Pharmacist scoped to Facility A (id=1) cannot propose outbound from Facility B (id=2)
    _login(client, "pharmacist_a", "medpulse-pharm")
    cross_fac = client.post(
        "/api/v1/transfers/propose",
        json={
            "source_facility_id": x_rec["source_facility_id"],  # Facility B (2)
            "target_facility_id": 1,
            "medicine_id": 1,
            "batch_id": x_rec["batch_id"],
            "quantity": 10,
            "rationale": "Cross facility attempt",
        },
    )
    assert cross_fac.status_code == 403

    # Pharmacist CAN propose outbound from Facility A (id=1) -> Facility B (Med Y surplus)
    y_rec = next(t for t in data["transfers"] if t["source_facility_id"] == 1 and t["medicine_id"] == 2)
    ok_prop = client.post(
        "/api/v1/transfers/propose",
        json={
            "source_facility_id": y_rec["source_facility_id"],
            "target_facility_id": y_rec["target_facility_id"],
            "medicine_id": y_rec["medicine_id"],
            "batch_id": y_rec["batch_id"],
            "quantity": y_rec["quantity"],
            "rationale": y_rec["rationale"],
        },
    )
    assert ok_prop.status_code == 201
    prop_id = ok_prop.json()["id"]

    # Pharmacist cannot approve transfers (Coordinator/Admin only)
    assert client.post(f"/api/v1/transfers/{prop_id}/approve").status_code == 403

    # 3. Coordinator executes recommendation for Med X -> Facility A stock jumps & risk drops
    _login(client, "coordinator", "medpulse-coord")
    exec_res = client.post(
        "/api/v1/transfers/approve-recommendation",
        json={
            "source_facility_id": x_rec["source_facility_id"],
            "target_facility_id": x_rec["target_facility_id"],
            "medicine_id": x_rec["medicine_id"],
            "batch_id": x_rec["batch_id"],
            "quantity": x_rec["quantity"],
            "rationale": x_rec["rationale"],
            "expiry_units_saved": x_rec["expiry_units_saved"],
        },
    )
    assert exec_res.status_code == 200
    assert exec_res.json()["status"] == "COMPLETED"

    # Verify lot & expiry preserved at Facility A and cache invalidated
    after_snap = client.get("/api/v1/intelligence/snapshot")
    assert after_snap.headers["X-Cache-Hit"] == "false"
    after_data = after_snap.json()
    fac_a_x_batches = [b for b in after_data["batches"] if b["facility_id"] == 1 and b["medicine_id"] == 1]
    assert any(
        b["lot_number"] == x_rec["lot_number"] and b["quantity"] == x_rec["quantity"] for b in fac_a_x_batches
    )

    logs = client.get("/api/v1/audit-logs").json()
    assert any(log["action"] == "TRANSFER_COMPLETED" for log in logs)


def test_concurrent_double_approval_race_returns_single_success_and_409(
    test_env: tuple[TestClient, sessionmaker],
) -> None:
    """Two simultaneous approvals on the same proposal/batch: 1 succeeds, 1 gets 409 Conflict."""
    client, TestSession = test_env
    _login(client, "coordinator", "medpulse-coord")
    snap = client.get("/api/v1/intelligence/snapshot").json()
    x_rec = next(t for t in snap["transfers"] if t["target_facility_id"] == 1 and t["medicine_id"] == 1)

    prop = client.post(
        "/api/v1/transfers/propose",
        json={
            "source_facility_id": x_rec["source_facility_id"],
            "target_facility_id": x_rec["target_facility_id"],
            "medicine_id": x_rec["medicine_id"],
            "batch_id": x_rec["batch_id"],
            "quantity": 30,
            "rationale": "Race test proposal",
        },
    ).json()
    tid = int(prop["id"])
    bid = int(prop["batch_id"])

    coord_user = AuthenticatedUser(
        username="coordinator",
        role=UserRole.SUPPLY_COORDINATOR,
        facility_id=None,
        workspace="demo",
    )

    def _attempt_approve() -> int:
        db = TestSession()
        try:
            approve_transfer(db, tid, coord_user, execute_immediately=True)
            return 200
        except Exception as exc:
            return getattr(exc, "status_code", 500)
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: _attempt_approve(), range(2)))

    assert sorted(statuses) == [200, 409]
    with TestSession() as db:
        donor_batch = db.get(InventoryBatch, bid)
        assert donor_batch is not None
        assert donor_batch.quantity == 15  # 45 - 30, never double-deducted!
        tr_row = db.get(TransferProposal, tid)
        assert tr_row is not None and tr_row.status == "COMPLETED"


def test_csv_injection_size_limit_and_demo_mode_gate(
    test_env: tuple[TestClient, sessionmaker],
) -> None:
    client, _ = test_env
    _login(client, "coordinator", "medpulse-coord")

    # Formula injection blocked on import
    evil_csv = (
        b"facility_code,medicine_code,lot_number,quantity,expiry_date\nFAC-A,MED-X,=CMD|calc,10,2027-01-15\n"
    )
    bad_res = client.post(
        "/api/v1/ingestion/csv",
        files={"file": ("evil.csv", evil_csv, "text/csv")},
    )
    assert bad_res.status_code == 422

    # Oversized >2MB rejected with 413
    huge_csv = b"facility_code,medicine_code,lot_number,quantity,expiry_date\n" + b"A" * (2 * 1024 * 1024 + 50)
    big_res = client.post(
        "/api/v1/ingestion/csv",
        files={"file": ("huge.csv", huge_csv, "text/csv")},
    )
    assert big_res.status_code == 413

    # Valid CSV import works and updates stock
    ok_csv = b"facility_code,medicine_code,lot_number,quantity,expiry_date\nFAC-A,MED-X,AX-NEW-01,25,2027-02-01\n"
    ok_res = client.post(
        "/api/v1/ingestion/csv",
        files={"file": ("valid.csv", ok_csv, "text/csv")},
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["rows_imported"] == 1

    # Export formula sanitization
    assert sanitize_csv_cell('=HYPERLINK("http://evil")').startswith("'=")
    assert sanitize_csv_cell("+SUM(A1)").startswith("'+")

    # Scenario switch to regional_network works
    sw = client.post("/api/v1/scenarios/switch", json={"scenario": "regional_network"})
    assert sw.status_code == 200
    reg_snap = client.get("/api/v1/intelligence/snapshot")
    assert reg_snap.status_code == 200
    assert len(reg_snap.json()["facilities"]) == 8

    # Demo mode disabled hides demo-personas endpoint
    app = client.app
    app.dependency_overrides[get_settings] = lambda: Settings(
        dev_mode=True, enable_demo_mode=False, medpulse_secret_key="x" * 32
    )
    assert client.get("/api/v1/auth/demo-personas").status_code == 404


def test_csv_rejects_non_finite_values_and_rolls_back_file(
    test_env: tuple[TestClient, sessionmaker],
) -> None:
    client, TestSession = test_env
    _login(client, "coordinator", "medpulse-coord")
    with TestSession() as db:
        before = len(db.scalars(select(ConsumptionRecord)).all())

    for value in ("nan", "inf", "-inf"):
        csv_body = (
            "facility_code,medicine_code,date,units_consumed\n"
            "FAC-A,MED-X,2026-11-30,2.0\n"
            f"FAC-A,MED-X,2026-12-01,{value}\n"
        ).encode()
        response = client.post(
            "/api/v1/ingestion/consumption-csv",
            files={"file": ("invalid.csv", csv_body, "text/csv")},
        )
        assert response.status_code == 422

    with TestSession() as db:
        assert len(db.scalars(select(ConsumptionRecord)).all()) == before


def test_real_vs_demo_workspace_isolation_and_registration(
    test_env: tuple[TestClient, sessionmaker],
) -> None:
    """3 demo personas stay in demo workspace; admin and new users share real data workspace."""
    client, _ = test_env

    # Reserved username cannot be registered
    bad_reg = client.post(
        "/api/v1/auth/register",
        json={"username": "coordinator", "full_name": "Fake", "password": "password123"},
    )
    assert bad_reg.status_code == 409

    # New user registers -> lands in empty real workspace
    reg = client.post(
        "/api/v1/auth/register",
        json={"username": "hospital_eval", "full_name": "City Evaluator", "password": "securepass1"},
    )
    assert reg.status_code == 201
    assert reg.json()["workspace"] == "real"

    snap_empty = client.get("/api/v1/intelligence/snapshot").json()
    assert snap_empty["workspace"] == "real"
    assert snap_empty["facilities"] == []

    # Real user cannot wipe demo scenarios
    assert client.post("/api/v1/scenarios/switch", json={"scenario": "regional_network"}).status_code == 403

    # Upload real batches CSV (auto-creates HOSP-1, HOSP-2, CEF-1G and seeds daily_consumption)
    real_csv = (
        b"facility_code,facility_name,latitude,longitude,medicine_code,medicine_name,"
        b"unit_cost,lot_number,quantity,expiry_date,daily_consumption\n"
        b"HOSP-1,City General,12.97,77.59,CEF-1G,Ceftriaxone,18.5,LOT-1,4,2027-01-20,2.0\n"
        b"HOSP-2,North Center,13.03,77.59,CEF-1G,Ceftriaxone,18.5,LOT-2,90,2026-12-26,1.5\n"
    )
    up = client.post(
        "/api/v1/ingestion/csv",
        files={"file": ("real_batches.csv", real_csv, "text/csv")},
    )
    assert up.status_code == 200
    assert up.json()["rows_imported"] == 2

    real_snap = client.get("/api/v1/intelligence/snapshot").json()
    assert len(real_snap["facilities"]) == 2
    assert len(real_snap["transfers"]) >= 1

    # Admin accesses the SAME real data uploaded by the new user
    _login(client, "admin", "medpulse-admin")
    admin_snap = client.get("/api/v1/intelligence/snapshot").json()
    assert admin_snap["workspace"] == "real"
    assert [f["code"] for f in admin_snap["facilities"]] == ["HOSP-1", "HOSP-2"]

    # Demo coordinator stays isolated in demo workspace (does NOT see HOSP-1/HOSP-2)
    _login(client, "coordinator", "medpulse-coord")
    demo_snap = client.get("/api/v1/intelligence/snapshot").json()
    assert demo_snap["workspace"] == "demo"
    assert [f["code"] for f in demo_snap["facilities"]] == ["FAC-A", "FAC-B", "FAC-C"]
    assert client.post("/api/v1/real/reset").status_code == 403


def test_forecast_detail_and_typed_copilot_contract(
    test_env: tuple[TestClient, sessionmaker],
) -> None:
    client, _ = test_env
    _login(client, "viewer", "medpulse-view")

    response = client.get("/api/v1/intelligence/forecast/1/1")
    assert response.status_code == 200
    detail = response.json()
    assert detail["forecast"]["facility_id"] == 1
    assert detail["forecast"]["medicine_id"] == 1
    assert len(detail["daily_curve"]) == 30
    assert all(batch["quantity"] > 0 for batch in detail["batches"])

    answer = client.post(
        "/api/v1/intelligence/copilot",
        json={"question": "Why is Facility A running out of Medicine X?"},
    )
    assert answer.status_code == 200
    assert isinstance(answer.json()["answer"], str)
    assert isinstance(answer.json()["evidence"], list)
    assert answer.json()["mode"] == "deterministic_causal_engine"


def test_transfer_rejection_and_procurement_persistence(
    test_env: tuple[TestClient, sessionmaker],
) -> None:
    client, _ = test_env
    _login(client, "coordinator", "medpulse-coord")
    snapshot = client.get("/api/v1/intelligence/snapshot").json()
    recommendation = snapshot["transfers"][0]

    proposal = client.post(
        "/api/v1/transfers/propose",
        json={
            "source_facility_id": recommendation["source_facility_id"],
            "target_facility_id": recommendation["target_facility_id"],
            "medicine_id": recommendation["medicine_id"],
            "batch_id": recommendation["batch_id"],
            "quantity": 1,
            "rationale": "Coordinator rejection workflow test",
        },
    )
    assert proposal.status_code == 201
    transfer_id = proposal.json()["id"]
    rejected = client.post(
        f"/api/v1/transfers/{transfer_id}/reject",
        json={"reason": "Stock reserved for local demand"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "REJECTED"
    assert client.post(f"/api/v1/transfers/{transfer_id}/approve").status_code == 409

    order = client.post(
        "/api/v1/procurement/approve",
        json={
            "facility_id": 1,
            "medicine_id": 1,
            "recommended_qty": 20,
            "estimated_cost": 360.0,
            "urgency": "HIGH",
            "rationale": "Net procurement persistence test",
        },
    )
    assert order.status_code == 201
    orders = client.get("/api/v1/procurement")
    assert orders.status_code == 200
    assert any(item["id"] == order.json()["id"] for item in orders.json())


def test_real_manual_data_workflow_and_reset(
    test_env: tuple[TestClient, sessionmaker],
) -> None:
    client, _ = test_env
    registration = client.post(
        "/api/v1/auth/register",
        json={"username": "manual_hospital", "full_name": "Manual Hospital", "password": "securepass1"},
    )
    assert registration.status_code == 201

    facility = client.post(
        "/api/v1/real/facilities",
        json={
            "code": "MAN-1",
            "name": "Manual General",
            "facility_type": "HOSPITAL",
            "latitude": 12.97,
            "longitude": 77.59,
            "has_cold_chain": True,
            "storage_capacity_units": 500,
        },
    )
    assert facility.status_code == 201
    medicine = client.post(
        "/api/v1/real/medicines",
        json={
            "code": "MAN-MED",
            "name": "Manual Medicine",
            "category": "Essential",
            "unit_label": "vials",
            "requires_cold_chain": False,
            "criticality_tier": "VITAL",
            "unit_cost": 10.0,
            "lead_time_days": 5,
            "min_order_qty": 10,
            "min_usable_shelf_life_days": 5,
        },
    )
    assert medicine.status_code == 201

    batch = client.post(
        "/api/v1/real/batches",
        json={
            "facility_id": facility.json()["id"],
            "medicine_id": medicine.json()["id"],
            "lot_number": "MAN-LOT-1",
            "quantity": 25,
            "expiry_date": "2027-01-15",
        },
    )
    assert batch.status_code == 201
    consumption = client.post(
        "/api/v1/real/consumption",
        json={
            "facility_id": facility.json()["id"],
            "medicine_id": medicine.json()["id"],
            "date": "2026-12-01",
            "units_consumed": 2.0,
        },
    )
    assert consumption.status_code == 201
    assert len(client.get("/api/v1/intelligence/snapshot").json()["facilities"]) == 1

    assert client.post("/api/v1/real/reset").status_code == 200
    empty = client.get("/api/v1/intelligence/snapshot").json()
    assert empty["facilities"] == []
    assert empty["medicines"] == []
    assert empty["batches"] == []
