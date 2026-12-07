import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { MatrixView } from './components/MatrixView';
import { RedistributionView } from './components/RedistributionView';
import { RiskBadge } from './components/RiskBadge';
import type { NetworkSnapshot, UserProfile } from './types/supply';

const MOCK_SNAPSHOT: NetworkSnapshot = {
  workspace: 'demo',
  scenario: 'benchmark_abc',
  reference_date: '2026-12-07',
  kpis: {
    critical_shortages: 2,
    high_risk_shortages: 1,
    recommended_transfers: 1,
    expiring_units_rescued: 12,
    expiring_value_rescued: 222,
    procurement_savings: 370,
    total_net_procurement_cost: 400,
    solve_time_ms: 4.2,
  },
  facilities: [
    {
      id: 1,
      code: 'FAC-A',
      name: 'Facility A',
      facility_type: 'HOSPITAL',
      latitude: 12.97,
      longitude: 77.59,
      has_cold_chain: true,
      storage_capacity_units: 500,
    },
    {
      id: 2,
      code: 'FAC-B',
      name: 'Facility B',
      facility_type: 'HOSPITAL',
      latitude: 13.03,
      longitude: 77.59,
      has_cold_chain: true,
      storage_capacity_units: 500,
    },
  ],
  medicines: [
    {
      id: 1,
      code: 'MED-X',
      name: 'Medicine X',
      category: 'Antibiotic',
      unit_label: 'vials',
      requires_cold_chain: false,
      criticality_tier: 'VITAL',
      unit_cost: 18.5,
      lead_time_days: 6,
      min_order_qty: 20,
      min_usable_shelf_life_days: 5,
    },
  ],
  batches: [],
  forecasts: [
    {
      facility_id: 1,
      medicine_id: 1,
      method: 'HOLT_SEASONAL',
      daily_demand_mean: 1.25,
      demand_std: 0.15,
      safety_stock: 0.6,
      total_on_hand: 5,
      incoming_pipeline: 0,
      outgoing_pipeline: 0,
      effective_stock: 5,
      days_until_stockout: 4.0,
      projected_stockout_date: '2026-12-11',
      risk_level: 'CRITICAL',
      demand_spike_pct: 18,
    },
    {
      facility_id: 2,
      medicine_id: 1,
      method: 'HOLT_SEASONAL',
      daily_demand_mean: 1.4,
      demand_std: 0.1,
      safety_stock: 0.5,
      total_on_hand: 100,
      incoming_pipeline: 0,
      outgoing_pipeline: 0,
      effective_stock: 100,
      days_until_stockout: 71.4,
      projected_stockout_date: null,
      risk_level: 'SAFE',
      demand_spike_pct: 0,
    },
  ],
  expiry_assessments: [],
  transfers: [
    {
      source_facility_id: 2,
      target_facility_id: 1,
      medicine_id: 1,
      batch_id: 2,
      lot_number: 'BX-204',
      expiry_date: '2026-12-27',
      quantity: 14,
      distance_km: 7.1,
      transit_days: 1,
      transport_cost: 14,
      expiry_units_saved: 12,
      expiry_value_saved: 222,
      donor_coverage_before: 71.4,
      donor_coverage_after: 61.4,
      target_coverage_before: 4.0,
      target_coverage_after: 15.2,
      priority_score: 88.5,
      rationale: 'Transfer 14 vials of Medicine X from Facility B to Facility A.',
    },
  ],
  procurements: [],
  explanations: [
    {
      scope: 'NETWORK_SUMMARY',
      entity_key: 'network',
      headline: '2 shortage risks detected; 1 MILP transfer rescues 12 expiring units.',
      why_happening: 'Facility A is running low on Medicine X.',
      affected_facilities: ['Facility A'],
      recommended_actions: ['Transfer 14 vials from Facility B'],
      quantified_impact: '$592 total savings',
      confidence_score: 0.92,
    },
  ],
};

describe('MedPulse UI Components', () => {
  it('renders colorblind-safe RiskBadge text labels', () => {
    render(<RiskBadge risk="CRITICAL" />);
    expect(screen.getByText('CRITICAL')).toBeInTheDocument();
  });

  it('renders Command Matrix KPIs and triggers cell drill-down', () => {
    const onSelectCell = vi.fn();
    render(
      <MatrixView
        snapshot={MOCK_SNAPSHOT}
        onSelectCell={onSelectCell}
        onGoToTransfers={vi.fn()}
      />,
    );
    expect(screen.getByText(/2 shortage risks detected/i)).toBeInTheDocument();
    const cellBtn = screen.getByRole('button', { name: /Inspect Facility A Medicine X/i });
    fireEvent.click(cellBtn);
    expect(onSelectCell).toHaveBeenCalledTimes(1);
  });

  it('enforces RBAC disabled state on Approve & Execute for VIEWER role', () => {
    const viewer: UserProfile = {
      username: 'viewer',
      full_name: 'Public Auditor',
      role: 'VIEWER',
      workspace: 'demo',
      facility_id: null,
    };
    render(
      <RedistributionView
        snapshot={MOCK_SNAPSHOT}
        proposals={[]}
        user={viewer}
        onMutated={vi.fn()}
        onError={vi.fn()}
      />,
    );
    const approveBtn = screen.getByRole('button', { name: /Approve & Execute/i });
    expect(approveBtn).toBeDisabled();
  });

  it('shows Real Data upload onboarding when real workspace has no facilities', () => {
    const emptyReal: NetworkSnapshot = {
      ...MOCK_SNAPSHOT,
      workspace: 'real',
      scenario: 'real_data',
      facilities: [],
      medicines: [],
      forecasts: [],
      transfers: [],
    };
    render(
      <MatrixView
        snapshot={emptyReal}
        canEditReal
        onSelectCell={vi.fn()}
        onGoToTransfers={vi.fn()}
      />,
    );
    expect(screen.getByText(/Real Data Workspace Active/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Upload Batches CSV/i })).toBeInTheDocument();
  });
});
