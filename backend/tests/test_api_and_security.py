"""API, security, RBAC, concurrency race, and CSV sanitization tests for M2."""

from __future__ import annotations

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.core.security import AuthenticatedUser, UserRole, hash_password, verify_password
from app.db.database import Base, build_engine, get_db
from app.db.seed import seed_scenario
from app.main import create_app
from app.models.models import InventoryBatch, TransferProposal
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
