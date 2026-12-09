"""Deterministic causal explanation engine and offline supply-chain Q&A copilot."""

from __future__ import annotations

from typing import Protocol, TypedDict

from app.engine.schemas import (
    BatchExpiryAssessment,
    CausalExplanation,
    ExpiryAction,
    FacilityInput,
    ForecastResult,
    MedicineInput,
    NetworkAnalysisOutput,
    ProcurementRecommendation,
    RiskLevel,
    TransferRecommendation,
)


class ExplanationProvider(Protocol):
    """Protocol for generating structured causal supply-chain explanations."""

    def explain_network(
        self,
        facilities: list[FacilityInput],
        medicines: list[MedicineInput],
        forecasts: tuple[ForecastResult, ...],
        expiry_assessments: tuple[BatchExpiryAssessment, ...],
        transfers: tuple[TransferRecommendation, ...],
        procurements: tuple[ProcurementRecommendation, ...],
    ) -> tuple[CausalExplanation, ...]:
        """Produce structured explanations for executive summary and key risks."""
        ...


class CausalExplainer:
    """Offline, zero-dependency deterministic causal intelligence explainer."""

    def explain_network(
        self,
        facilities: list[FacilityInput],
        medicines: list[MedicineInput],
        forecasts: tuple[ForecastResult, ...],
        expiry_assessments: tuple[BatchExpiryAssessment, ...],
        transfers: tuple[TransferRecommendation, ...],
        procurements: tuple[ProcurementRecommendation, ...],
    ) -> tuple[CausalExplanation, ...]:
        fac_by_id = {f.id: f for f in facilities}
        med_by_id = {m.id: m for m in medicines}
        explanations: list[CausalExplanation] = []

        critical = [f for f in forecasts if f.risk_level in (RiskLevel.CRITICAL, RiskLevel.HIGH)]
        at_risk_exp = [e for e in expiry_assessments if e.action == ExpiryAction.REDISTRIBUTE_PRIORITY]
        total_saved_units = sum(t.expiry_units_saved for t in transfers)
        total_saved_val = sum(t.expiry_value_saved for t in transfers) + sum(
            p.cost_saved_via_redistribution for p in procurements
        )

        # 1. Network Executive Summary
        affected_names = tuple(
            sorted({fac_by_id[f.facility_id].name for f in critical if f.facility_id in fac_by_id})
        )
        explanations.append(
            CausalExplanation(
                scope="NETWORK_SUMMARY",
                entity_key="network",
                headline=(
                    f"{len(critical)} shortage risks detected; {len(transfers)} MILP transfers "
                    f"rescue {total_saved_units} expiring units (${total_saved_val:,.0f} total value)."
                ),
                why_happening=(
                    f"Demand imbalances and upcoming lot expiries affect {len(affected_names)} "
                    f"facilities while {len(at_risk_exp)} surplus lots face under-consumption locally."
                ),
                affected_facilities=affected_names or ("All facilities balanced",),
                recommended_actions=tuple(t.rationale for t in transfers[:3])
                or ("No immediate inter-facility transfers required.",),
                quantified_impact=(
                    f"${total_saved_val:,.2f} combined expiry & procurement savings; "
                    f"{len(transfers)} optimal routes queued."
                ),
                confidence_score=0.92,
            )
        )

        # 2. Per-Critical-Shortage Causal Breakdowns
        transfers_by_target: dict[tuple[int, int], list[TransferRecommendation]] = {}
        for tr in transfers:
            transfers_by_target.setdefault((tr.target_facility_id, tr.medicine_id), []).append(tr)

        for fc in sorted(critical, key=lambda item: item.days_until_stockout)[:6]:
            fac = fac_by_id[fc.facility_id]
            med = med_by_id[fc.medicine_id]
            matching = transfers_by_target.get((fc.facility_id, fc.medicine_id), [])

            spike_txt = (
                f"Recent 7-day demand shifted {fc.demand_spike_pct:+.1f}% vs prior baseline; "
                if abs(fc.demand_spike_pct) >= 5.0
                else ""
            )
            why = (
                f"{spike_txt}{fac.name} holds {fc.effective_stock} effective {med.unit_label} "
                f"at {fc.daily_demand_mean:.2f}/day ({fc.method.value}), leaving "
                f"{fc.days_until_stockout:.1f} days of FEFO-usable supply vs "
                f"{med.lead_time_days}d supplier lead time."
            )
            actions = (
                tuple(t.rationale for t in matching)
                if matching
                else (
                    f"No compliant surplus donor within transit limits; "
                    f"trigger urgent procurement of {med.min_order_qty}+ units.",
                )
            )
            total_in = sum(t.quantity for t in matching)
            impact = (
                f"Proposed inbound transfer of {total_in} units extends coverage to "
                f"{matching[-1].target_coverage_after:.1f} days."
                if matching
                else f"Unmitigated stockout risk in {fc.days_until_stockout:.1f} days."
            )
            explanations.append(
                CausalExplanation(
                    scope="STOCKOUT_ALERT",
                    entity_key=f"{fac.code}:{med.code}",
                    headline=(
                        f"{fac.name} — {med.name} ({fc.risk_level.value}, {fc.days_until_stockout:.1f}d left)"
                    ),
                    why_happening=why,
                    affected_facilities=(fac.name,),
                    recommended_actions=actions,
                    quantified_impact=impact,
                    confidence_score=0.90 if fc.daily_demand_mean > 0 else 0.70,
                )
            )

        return tuple(explanations)


class CopilotResponse(TypedDict):
    """Structured offline Q&A response."""

    answer: str
    evidence: list[str]
    mode: str


class OfflineCopilot:
    """Deterministic keyword-and-entity Q&A responder over live NetworkAnalysisOutput."""

    def answer(
        self,
        question: str,
        analysis: NetworkAnalysisOutput,
        facilities: list[FacilityInput],
        medicines: list[MedicineInput],
    ) -> CopilotResponse:
        q = question.lower().strip()
        fac_by_id = {f.id: f for f in facilities}
        med_by_id = {m.id: m for m in medicines}

        matched_facs = [f for f in facilities if f.name.lower() in q or f.code.lower() in q]
        matched_meds = [m for m in medicines if m.name.lower() in q or m.code.lower() in q]

        lines: list[str] = []
        evidence: list[str] = []

        if "expir" in q or "waste" in q or "lot" in q:
            risky = [e for e in analysis.expiry_assessments if e.at_risk_expiring_units >= 1.0][:5]
            if not risky:
                lines.append("No batches currently face material expiry risk under projected FEFO demand.")
            else:
                noun = "batch" if len(risky) == 1 else "batches"
                lines.append(f"Top {len(risky)} {noun} at risk of expiring before local consumption:")
                for item in risky:
                    fac = fac_by_id[item.facility_id]
                    med = med_by_id[item.medicine_id]
                    lines.append(
                        f"- {fac.name} | {med.name} (Lot {item.lot_number}): "
                        f"{item.at_risk_expiring_units:.0f} of {item.quantity} units at risk "
                        f"(${item.at_risk_value:,.2f}, expires in {item.days_to_expiry}d) -> {item.action.value}"
                    )
                    evidence.append(f"Lot {item.lot_number}: {item.at_risk_expiring_units:.0f}u at risk")

        elif "procure" in q or "order" in q or "buy" in q or "save" in q:
            total_cost = sum(p.estimated_cost for p in analysis.procurements)
            total_saved = sum(p.cost_saved_via_redistribution for p in analysis.procurements)
            lines.append(
                f"Net procurement plan totals ${total_cost:,.2f} across {len(analysis.procurements)} items, "
                f"with ${total_saved:,.2f} saved via inter-facility redistribution."
            )
            for p in analysis.procurements[:4]:
                lines.append(f"- {p.rationale}")
                evidence.append(f"{med_by_id[p.medicine_id].code}: order {p.recommended_order_qty}u")

        elif "transfer" in q or "redistribut" in q or "move" in q:
            if not analysis.transfers:
                lines.append("No feasible inter-facility transfers are recommended under current constraints.")
            else:
                lines.append(f"MILP optimizer recommends {len(analysis.transfers)} transfers:")
                for tr in analysis.transfers[:5]:
                    lines.append(f"- {tr.rationale}")
                    evidence.append(f"{tr.quantity}u Lot {tr.lot_number} (score {tr.priority_score})")

        else:
            # Filter forecasts by matched facility/medicine or top critical items
            fc_pool = list(analysis.forecasts)
            if matched_facs:
                f_ids = {f.id for f in matched_facs}
                fc_pool = [fc for fc in fc_pool if fc.facility_id in f_ids]
            if matched_meds:
                m_ids = {m.id for m in matched_meds}
                fc_pool = [fc for fc in fc_pool if fc.medicine_id in m_ids]
            fc_pool.sort(key=lambda item: item.days_until_stockout)

            if fc_pool:
                lines.append("Supply risk & coverage summary:")
                for fc in fc_pool[:5]:
                    fac = fac_by_id[fc.facility_id]
                    med = med_by_id[fc.medicine_id]
                    lines.append(
                        f"- {fac.name} | {med.name}: {fc.effective_stock} units, "
                        f"{fc.daily_demand_mean:.2f}/day ({fc.method.value}), "
                        f"{fc.days_until_stockout:.1f}d until stockout [{fc.risk_level.value}]"
                    )
                    evidence.append(f"{fac.code}/{med.code}: {fc.days_until_stockout:.1f}d")

            if analysis.transfers:
                matching_tr = [
                    tr
                    for tr in analysis.transfers
                    if (
                        not matched_facs
                        or tr.target_facility_id in {f.id for f in matched_facs}
                        or tr.source_facility_id in {f.id for f in matched_facs}
                    )
                    and (not matched_meds or tr.medicine_id in {m.id for m in matched_meds})
                ]
                if matching_tr:
                    lines.append("Recommended actions:")
                    for tr in matching_tr[:3]:
                        lines.append(f"- {tr.rationale}")

        if not lines:
            lines.append(analysis.explanations[0].headline if analysis.explanations else "Network status nominal.")

        return {
            "answer": "\n".join(lines),
            "evidence": evidence,
            "mode": "deterministic_causal_engine",
        }
