"""Workspace-isolated supply intelligence orchestration with bounded LRU caching."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
from threading import Lock

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engine import (
    BatchInput,
    ConsumptionPoint,
    CriticalityTier,
    FacilityInput,
    InTransitTransfer,
    MedicineInput,
    NetworkAnalysisOutput,
    SimulationParams,
    analyze_network,
)
from app.models.models import (
    ConsumptionRecord,
    Facility,
    InventoryBatch,
    Medicine,
    SystemState,
    TransferProposal,
)


@dataclass(frozen=True, slots=True)
class CachedSnapshot:
    """Immutable snapshot of workspace DB inputs + computed intelligence."""

    workspace: str
    scenario: str
    reference_date: date
    facilities: tuple[FacilityInput, ...]
    medicines: tuple[MedicineInput, ...]
    batches: tuple[BatchInput, ...]
    analysis: NetworkAnalysisOutput


_CacheKey = tuple[int, str, str, int, float, int, float]


class _SnapshotCache:
    """Thread-safe bounded LRU cache invalidated via version bump on writes."""

    def __init__(self, maxsize: int = 64) -> None:
        self._maxsize = maxsize
        self._version = 0
        self._store: OrderedDict[_CacheKey, CachedSnapshot] = OrderedDict()
        self._lock = Lock()

    @property
    def version(self) -> int:
        with self._lock:
            return self._version

    def invalidate(self) -> None:
        with self._lock:
            self._version += 1
            self._store.clear()

    def get(self, key: _CacheKey) -> CachedSnapshot | None:
        with self._lock:
            item = self._store.get(key)
            if item is not None:
                self._store.move_to_end(key)
            return item

    def put(self, key: _CacheKey, value: CachedSnapshot) -> None:
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            elif len(self._store) >= self._maxsize:
                self._store.popitem(last=False)
            self._store[key] = value


_SNAPSHOT_CACHE = _SnapshotCache(maxsize=64)


def invalidate_intelligence_cache() -> None:
    """Invalidate all cached intelligence snapshots after any data mutation."""
    _SNAPSHOT_CACHE.invalidate()


def get_network_snapshot(
    db: Session,
    workspace: str = "demo",
    horizon_days: int = 30,
    demand_multiplier: float = 1.0,
    lead_time_delta_days: int = 0,
    max_transit_distance_km: float = 250.0,
) -> tuple[CachedSnapshot, bool]:
    """Return supply intelligence snapshot strictly scoped to `workspace`."""
    state = db.scalar(select(SystemState).where(SystemState.workspace == workspace))
    default_scenario = "real_data" if workspace == "real" else "benchmark_abc"
    scenario = state.active_scenario if state else default_scenario
    ref_date = state.reference_date if state else date.today()

    version = _SNAPSHOT_CACHE.version
    key: _CacheKey = (
        version,
        workspace,
        scenario,
        horizon_days,
        round(demand_multiplier, 4),
        lead_time_delta_days,
        round(max_transit_distance_km, 2),
    )
    cached = _SNAPSHOT_CACHE.get(key)
    if cached is not None:
        return cached, True

    fac_rows = db.scalars(select(Facility).where(Facility.workspace == workspace).order_by(Facility.id)).all()
    med_rows = db.scalars(select(Medicine).where(Medicine.workspace == workspace).order_by(Medicine.id)).all()
    batch_rows = db.scalars(
        select(InventoryBatch).where(InventoryBatch.workspace == workspace).order_by(InventoryBatch.id)
    ).all()
    cons_rows = db.scalars(
        select(ConsumptionRecord).where(ConsumptionRecord.workspace == workspace).order_by(ConsumptionRecord.date)
    ).all()
    pipeline_rows = db.scalars(
        select(TransferProposal).where(
            TransferProposal.workspace == workspace,
            TransferProposal.status.in_(("APPROVED", "IN_TRANSIT")),
        )
    ).all()

    facilities = [
        FacilityInput(
            id=f.id,
            code=f.code,
            name=f.name,
            facility_type=f.facility_type,
            latitude=f.latitude,
            longitude=f.longitude,
            has_cold_chain=f.has_cold_chain,
            storage_capacity_units=f.storage_capacity_units,
        )
        for f in fac_rows
    ]
    medicines = [
        MedicineInput(
            id=m.id,
            code=m.code,
            name=m.name,
            category=m.category,
            unit_label=m.unit_label,
            requires_cold_chain=m.requires_cold_chain,
            criticality_tier=CriticalityTier(m.criticality_tier),
            unit_cost=m.unit_cost,
            lead_time_days=m.lead_time_days,
            min_order_qty=m.min_order_qty,
            min_usable_shelf_life_days=m.min_usable_shelf_life_days,
        )
        for m in med_rows
    ]
    batches = [
        BatchInput(
            id=b.id,
            facility_id=b.facility_id,
            medicine_id=b.medicine_id,
            lot_number=b.lot_number,
            quantity=b.quantity,
            expiry_date=b.expiry_date,
            received_date=b.received_date,
        )
        for b in batch_rows
    ]
    consumption = [
        ConsumptionPoint(
            facility_id=c.facility_id,
            medicine_id=c.medicine_id,
            date=c.date,
            units_consumed=c.units_consumed,
        )
        for c in cons_rows
    ]
    in_transit = [
        InTransitTransfer(
            id=tr.id,
            source_facility_id=tr.source_facility_id,
            target_facility_id=tr.target_facility_id,
            medicine_id=tr.medicine_id,
            batch_id=tr.batch_id,
            quantity=tr.quantity,
            expiry_date=tr.expiry_date,
            arrival_day_offset=max(1, tr.transit_days),
        )
        for tr in pipeline_rows
    ]

    params = SimulationParams(
        horizon_days=horizon_days,
        demand_multiplier=demand_multiplier,
        lead_time_delta_days=lead_time_delta_days,
        max_transit_distance_km=max_transit_distance_km,
        reference_date=ref_date,
    )
    analysis = analyze_network(
        facilities=facilities,
        medicines=medicines,
        batches=batches,
        consumption=consumption,
        in_transit=in_transit,
        params=params,
    )
    snapshot = CachedSnapshot(
        workspace=workspace,
        scenario=scenario,
        reference_date=ref_date,
        facilities=tuple(facilities),
        medicines=tuple(medicines),
        batches=tuple(batches),
        analysis=analysis,
    )
    _SNAPSHOT_CACHE.put(key, snapshot)
    return snapshot, False
