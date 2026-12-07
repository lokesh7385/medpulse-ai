"""Unit, mathematical constraint, and scale benchmark tests for M1 engine."""

from __future__ import annotations

import random
from datetime import date, timedelta

from app.engine import (
    BatchInput,
    ConsumptionPoint,
    CriticalityTier,
    FacilityInput,
    ForecastMethod,
    InTransitTransfer,
    MedicineInput,
    OfflineCopilot,
    RiskLevel,
    SimulationParams,
    analyze_network,
    forecast_network,
)

REF_DATE = date(2026, 12, 7)


def _make_history(
    fac_id: int, med_id: int, days: int, daily_qty: float, sparse: bool = False
) -> list[ConsumptionPoint]:
    pts: list[ConsumptionPoint] = []
    for i in range(days):
        d = REF_DATE - timedelta(days=days - i)
        val = (daily_qty if i % 3 == 0 else 0.0) if sparse else daily_qty
        pts.append(ConsumptionPoint(fac_id, med_id, d, val))
    return pts


def test_adaptive_forecaster_model_selection_and_non_negativity() -> None:
    fac = FacilityInput(1, "F1", "Test Clinic", "CLINIC", 12.97, 77.59, True, 500)
    m_holt = MedicineInput(
        1, "M1", "Med Holt", "Antibiotic", "vials", False, CriticalityTier.VITAL, 10.0, 5, 10, 7
    )
    m_ewma = MedicineInput(
        2, "M2", "Med EWMA", "Analgesic", "tabs", False, CriticalityTier.STANDARD, 5.0, 5, 10, 7
    )
    m_croston = MedicineInput(
        3, "M3", "Med Croston", "Antivenom", "vials", False, CriticalityTier.VITAL, 40.0, 5, 5, 7
    )

    batches = [
        BatchInput(1, 1, 1, "L1", 100, REF_DATE + timedelta(days=60), REF_DATE - timedelta(days=10)),
        BatchInput(2, 1, 2, "L2", 100, REF_DATE + timedelta(days=60), REF_DATE - timedelta(days=10)),
        BatchInput(3, 1, 3, "L3", 100, REF_DATE + timedelta(days=60), REF_DATE - timedelta(days=10)),
    ]
    consumption = (
        _make_history(1, 1, 30, 5.0) + _make_history(1, 2, 14, 4.0) + _make_history(1, 3, 25, 3.0, sparse=True)
    )
    results = forecast_network(
        [fac],
        [m_holt, m_ewma, m_croston],
        batches,
        consumption,
        [],
        SimulationParams(reference_date=REF_DATE),
    )
    by_med = {r.medicine_id: r for r in results}
    assert by_med[1].method == ForecastMethod.HOLT_SEASONAL
    assert by_med[2].method == ForecastMethod.EWMA
    assert by_med[3].method == ForecastMethod.CROSTON
    for r in results:
        assert r.daily_demand_mean >= 0.0
        assert r.safety_stock >= 0.0
        for pt in r.daily_curve:
            assert 0.0 <= pt.lower_bound <= pt.predicted_demand <= pt.upper_bound


def test_fefo_coupled_stockout_drops_expired_batch_early() -> None:
    """50 units expiring in 3 days at 2/day demand must stock out at day 3, not day 25."""
    fac = FacilityInput(1, "F1", "Hospital A", "HOSPITAL", 12.97, 77.59, True, 500)
    med = MedicineInput(1, "MX", "Med X", "Critical", "vials", False, CriticalityTier.VITAL, 20.0, 5, 10, 5)
    batches = [
        BatchInput(1, 1, 1, "EXP-SOON", 50, REF_DATE + timedelta(days=3), REF_DATE - timedelta(days=30)),
    ]
    consumption = _make_history(1, 1, 25, 2.0)
    res = forecast_network([fac], [med], batches, consumption, [], SimulationParams(reference_date=REF_DATE))[0]
    assert res.days_until_stockout == 3.0
    assert res.risk_level == RiskLevel.CRITICAL
    assert res.daily_curve[3].expired_today > 40.0


def test_benchmark_abc_prompt_scenario_solved_accurately() -> None:
    """Exact Facility A/B/C and Medicine X/Y/Z benchmark from problem statement."""
    facilities = [
        FacilityInput(1, "FAC-A", "Facility A", "HOSPITAL", 12.9716, 77.5946, True, 500),
        FacilityInput(2, "FAC-B", "Facility B", "HOSPITAL", 13.0358, 77.5970, True, 500),
        FacilityInput(3, "FAC-C", "Facility C", "HOSPITAL", 12.9352, 77.6245, True, 500),
    ]
    medicines = [
        MedicineInput(
            1,
            "MED-X",
            "Medicine X (Ceftriaxone)",
            "Antibiotic",
            "vials",
            False,
            CriticalityTier.VITAL,
            18.0,
            6,
            10,
            5,
        ),
        MedicineInput(
            2, "MED-Y", "Medicine Y (Insulin)", "Endocrine", "pens", True, CriticalityTier.VITAL, 24.0, 5, 10, 5
        ),
        MedicineInput(
            3,
            "MED-Z",
            "Medicine Z (Amoxicillin)",
            "Antibiotic",
            "packs",
            False,
            CriticalityTier.ESSENTIAL,
            8.0,
            5,
            15,
            5,
        ),
    ]
    # Exact inventory counts from prompt:
    # Med X: A=5, B=100, C=20
    # Med Y: A=80, B=10, C=15
    # Med Z: A=20, B=15, C=120
    batches = [
        BatchInput(1, 1, 1, "AX-1", 5, REF_DATE + timedelta(days=45), REF_DATE - timedelta(days=10)),
        BatchInput(2, 2, 1, "BX-EXP", 40, REF_DATE + timedelta(days=20), REF_DATE - timedelta(days=40)),
        BatchInput(3, 2, 1, "BX-2", 60, REF_DATE + timedelta(days=120), REF_DATE - timedelta(days=10)),
        BatchInput(4, 3, 1, "CX-1", 20, REF_DATE + timedelta(days=90), REF_DATE - timedelta(days=10)),
        BatchInput(5, 1, 2, "AY-EXP", 50, REF_DATE + timedelta(days=25), REF_DATE - timedelta(days=30)),
        BatchInput(6, 1, 2, "AY-2", 30, REF_DATE + timedelta(days=120), REF_DATE - timedelta(days=10)),
        BatchInput(7, 2, 2, "BY-1", 10, REF_DATE + timedelta(days=60), REF_DATE - timedelta(days=10)),
        BatchInput(8, 3, 2, "CY-1", 15, REF_DATE + timedelta(days=60), REF_DATE - timedelta(days=10)),
        BatchInput(9, 1, 3, "AZ-1", 20, REF_DATE + timedelta(days=90), REF_DATE - timedelta(days=10)),
        BatchInput(10, 2, 3, "BZ-1", 15, REF_DATE + timedelta(days=90), REF_DATE - timedelta(days=10)),
        BatchInput(11, 3, 3, "CZ-EXP", 60, REF_DATE + timedelta(days=22), REF_DATE - timedelta(days=40)),
        BatchInput(12, 3, 3, "CZ-2", 60, REF_DATE + timedelta(days=140), REF_DATE - timedelta(days=10)),
    ]
    consumption = (
        _make_history(1, 1, 30, 1.25)  # A runs out of Med X in 4.0 days!
        + _make_history(2, 1, 30, 1.5)  # B consumes 1.5/day -> BX-EXP (40u in 20d) has ~10u expiring!
        + _make_history(3, 1, 30, 1.0)
        + _make_history(1, 2, 30, 1.5)
        + _make_history(2, 2, 30, 2.5)  # B runs out of Med Y in 4.0 days!
        + _make_history(3, 2, 30, 1.5)
        + _make_history(1, 3, 30, 2.5)
        + _make_history(2, 3, 30, 3.0)
        + _make_history(3, 3, 30, 2.0)
    )

    out = analyze_network(
        facilities,
        medicines,
        batches,
        consumption,
        [],
        SimulationParams(reference_date=REF_DATE),
    )

    fc_ax = next(f for f in out.forecasts if f.facility_id == 1 and f.medicine_id == 1)
    assert 3.5 <= fc_ax.days_until_stockout <= 4.5
    assert fc_ax.risk_level == RiskLevel.CRITICAL

    # Must recommend transferring Medicine X from Facility B (id=2) to Facility A (id=1)
    x_transfers = [t for t in out.transfers if t.medicine_id == 1 and t.target_facility_id == 1]
    assert len(x_transfers) >= 1
    assert x_transfers[0].source_facility_id == 2
    assert x_transfers[0].lot_number == "BX-EXP"
    assert x_transfers[0].donor_coverage_after >= 7.0
    assert x_transfers[0].donor_coverage_after <= x_transfers[0].donor_coverage_before
    assert x_transfers[0].expiry_units_saved > 0

    # Copilot Q&A answers clearly offline
    copilot = OfflineCopilot()
    qa = copilot.answer("Why is Facility A running out of Medicine X?", out, facilities, medicines)
    assert "Facility A" in str(qa["answer"])
    assert "Medicine X" in str(qa["answer"])


def test_recipient_absorption_cap_prevents_relocating_expiry_waste() -> None:
    """Target consuming 2/day over 9 remaining usable days can absorb at most 18 units (less any earlier stock)."""
    facilities = [
        FacilityInput(1, "DON", "Donor", "HOSPITAL", 12.97, 77.59, True, 1000),
        FacilityInput(2, "REC", "Recipient", "HOSPITAL", 12.98, 77.60, True, 1000),
    ]
    med = MedicineInput(1, "M1", "Med", "Cat", "vials", False, CriticalityTier.VITAL, 15.0, 5, 5, 4)
    batches = [
        BatchInput(1, 1, 1, "DON-EXP", 200, REF_DATE + timedelta(days=10), REF_DATE - timedelta(days=20)),
        # Recipient has 4 units expiring in 5 days -> eats 4 of the 18-unit absorption budget!
        BatchInput(2, 2, 1, "REC-OLD", 4, REF_DATE + timedelta(days=5), REF_DATE - timedelta(days=20)),
    ]
    consumption = _make_history(1, 1, 30, 1.0) + _make_history(2, 1, 30, 2.0)
    out = analyze_network(
        facilities,
        [med],
        batches,
        consumption,
        [],
        SimulationParams(reference_date=REF_DATE, target_coverage_days=30.0),
    )
    assert len(out.transfers) == 1
    # 9 usable days (10 - 1 transit) * 2/day = 18 minus 4 earlier expiring units = 14 max!
    assert out.transfers[0].quantity <= 14


def test_cold_chain_storage_capacity_and_pipeline_awareness() -> None:
    facilities = [
        FacilityInput(1, "DON", "Donor", "DEPOT", 12.97, 77.59, True, 1000),
        FacilityInput(2, "NOCOLD", "No Cold Chain", "CLINIC", 12.98, 77.60, False, 100),
        FacilityInput(3, "TIGHT", "Tight Storage", "CLINIC", 12.99, 77.61, True, 20),
    ]
    med = MedicineInput(1, "INS", "Insulin", "Endocrine", "pens", True, CriticalityTier.VITAL, 25.0, 5, 5, 5)
    batches = [
        BatchInput(1, 1, 1, "D1", 100, REF_DATE + timedelta(days=60), REF_DATE - timedelta(days=5)),
        BatchInput(2, 3, 1, "T1", 10, REF_DATE + timedelta(days=60), REF_DATE - timedelta(days=5)),
    ]
    # Already 5 units in-transit to TIGHT -> only 5 units storage headroom left (20 - 10 - 5 = 5)
    pipeline = [InTransitTransfer(99, 1, 3, 1, 1, 5, REF_DATE + timedelta(days=60), 1)]
    consumption = _make_history(1, 1, 30, 1.0) + _make_history(2, 1, 30, 5.0) + _make_history(3, 1, 30, 5.0)

    out = analyze_network(
        facilities, [med], batches, consumption, pipeline, SimulationParams(reference_date=REF_DATE)
    )
    # Never transfer cold-chain med to NOCOLD (id=2)
    assert all(t.target_facility_id != 2 for t in out.transfers)
    # Respects storage headroom (5 units max) on TIGHT (id=3)
    tight_recv = sum(t.quantity for t in out.transfers if t.target_facility_id == 3)
    assert tight_recv <= 5


def test_scale_benchmark_50x50_network_under_500ms() -> None:
    """50 facilities x 50 medicines (2,500 pairs) must solve end-to-end in < 500ms."""
    rng = random.Random(42)
    facilities = [
        FacilityInput(
            id=i + 1,
            code=f"FAC-{i + 1:02d}",
            name=f"Facility {i + 1}",
            facility_type="HOSPITAL" if i % 3 == 0 else "CLINIC",
            latitude=12.8 + rng.uniform(0.0, 0.5),
            longitude=77.4 + rng.uniform(0.0, 0.5),
            has_cold_chain=(i % 4 != 0),
            storage_capacity_units=50000,
        )
        for i in range(50)
    ]
    medicines = [
        MedicineInput(
            id=m + 1,
            code=f"MED-{m + 1:02d}",
            name=f"Medicine {m + 1}",
            category="Essential",
            unit_label="units",
            requires_cold_chain=(m % 5 == 0),
            criticality_tier=CriticalityTier.VITAL if m % 3 == 0 else CriticalityTier.ESSENTIAL,
            unit_cost=10.0 + m,
            lead_time_days=5,
            min_order_qty=10,
            min_usable_shelf_life_days=5,
        )
        for m in range(50)
    ]

    batches: list[BatchInput] = []
    consumption: list[ConsumptionPoint] = []
    bid = 1
    for fac in facilities:
        for med in medicines:
            is_surplus = (fac.id + med.id) % 5 == 0
            qty = 180 if is_surplus else (6 if (fac.id + med.id) % 4 == 0 else 45)
            exp_days = 22 if is_surplus else 90
            batches.append(
                BatchInput(
                    id=bid,
                    facility_id=fac.id,
                    medicine_id=med.id,
                    lot_number=f"L{bid}",
                    quantity=qty,
                    expiry_date=REF_DATE + timedelta(days=exp_days),
                    received_date=REF_DATE - timedelta(days=15),
                )
            )
            bid += 1
            base_d = 3.0 if qty < 15 else 1.5
            for d_off in range(21):
                consumption.append(
                    ConsumptionPoint(
                        facility_id=fac.id,
                        medicine_id=med.id,
                        date=REF_DATE - timedelta(days=21 - d_off),
                        units_consumed=base_d + (0.3 if d_off % 2 == 0 else 0.0),
                    )
                )

    out = analyze_network(
        facilities,
        medicines,
        batches,
        consumption,
        [],
        SimulationParams(reference_date=REF_DATE),
    )
    assert len(out.forecasts) == 2500
    assert len(out.transfers) > 0
    assert out.solve_time_ms < 500.0, f"50x50 solve took {out.solve_time_ms}ms (limit 500ms)"
