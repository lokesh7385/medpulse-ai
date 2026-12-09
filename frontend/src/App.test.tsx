import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from './api/client';
import { ForecastDrawer } from './components/ForecastDrawer';
import { LoginGate } from './components/LoginGate';
import { MatrixView } from './components/MatrixView';
import { RealDataPanel } from './components/RealDataPanel';
import { RedistributionView } from './components/RedistributionView';
import { RiskBadge } from './components/RiskBadge';
import { SimulatorView } from './components/SimulatorView';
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

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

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
    expect(approveBtn).toHaveAttribute('aria-describedby', 'viewer-rbac-note');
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

  it('requires confirmation before clearing real workspace data', async () => {
    const reset = vi.spyOn(api, 'resetRealWorkspace').mockResolvedValue({ status: 'cleared' });
    render(
      <RealDataPanel
        facilities={MOCK_SNAPSHOT.facilities}
        medicines={MOCK_SNAPSHOT.medicines}
        canEdit
        onDataMutated={vi.fn()}
        onError={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /Clear Real Data/i }));
    expect(screen.getByRole('alertdialog')).toBeInTheDocument();
    expect(reset).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
    expect(reset).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: /Clear Real Data/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Clear all data' }));
    await waitFor(() => expect(reset).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument());
  });

  it('moves focus into the forecast dialog and restores it on close', () => {
    vi.spyOn(api, 'forecastDetail').mockReturnValue(new Promise<never>(() => {}));
    const opener = document.createElement('button');
    document.body.appendChild(opener);
    opener.focus();
    const onClose = vi.fn();
    const props = {
      facility: MOCK_SNAPSHOT.facilities[0],
      medicine: MOCK_SNAPSHOT.medicines[0],
      sim: { demand_multiplier: 1, lead_time_delta_days: 0, max_transit_distance_km: 250 },
      onClose,
    };
    const { rerender } = render(<ForecastDrawer {...props} />);

    expect(screen.getByRole('button', { name: 'Close forecast drawer' })).toHaveFocus();
    expect(document.body.style.overflow).toBe('hidden');
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(screen.getByRole('button', { name: 'Close forecast drawer' })).toHaveFocus();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);

    rerender(<ForecastDrawer {...props} facility={null} medicine={null} />);
    expect(opener).toHaveFocus();
    expect(document.body.style.overflow).not.toBe('hidden');
    opener.remove();
  });

  it('exposes authentication mode state and appropriate password autocomplete', () => {
    render(<LoginGate onAuthenticated={vi.fn()} />);
    const modeGroup = screen.getByRole('group', { name: 'Authentication mode' });
    const signIn = within(modeGroup).getByRole('button', { name: 'Sign In' });
    const register = within(modeGroup).getByRole('button', { name: 'New Account (Real Data)' });
    expect(signIn).toHaveAttribute('aria-pressed', 'true');
    expect(register).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByLabelText('Password')).toHaveAttribute('autocomplete', 'current-password');

    fireEvent.click(register);
    expect(signIn).toHaveAttribute('aria-pressed', 'false');
    expect(register).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByLabelText('Password')).toHaveAttribute('autocomplete', 'new-password');
  });

  it('preserves simulation query and transfer request serialization', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true,
      json: async () => MOCK_SNAPSHOT,
    } as Response);

    await api.snapshot({ demand_multiplier: 1.2, lead_time_delta_days: 2, max_transit_distance_km: 300 });
    expect(fetchMock.mock.calls[0][0]).toBe(
      '/api/v1/intelligence/snapshot?demand_multiplier=1.2&lead_time_delta_days=2&max_transit_distance_km=300',
    );

    await api.approveRecommendation(MOCK_SNAPSHOT.transfers[0]);
    const init = fetchMock.mock.calls[1][1];
    expect(JSON.parse(String(init?.body))).toEqual({
      source_facility_id: 2,
      target_facility_id: 1,
      medicine_id: 1,
      batch_id: 2,
      quantity: 14,
      rationale: 'Transfer 14 vials of Medicine X from Facility B to Facility A.',
      expiry_units_saved: 12,
    });
  });

  it('reports simulation failures and clearly labels the baseline fallback', async () => {
    vi.useFakeTimers();
    vi.spyOn(api, 'snapshot').mockRejectedValue(new Error('Solver unavailable'));
    render(
      <SimulatorView
        baseline={MOCK_SNAPSHOT}
        sim={{ demand_multiplier: 1, lead_time_delta_days: 0, max_transit_distance_km: 250 }}
        onChangeSim={vi.fn()}
      />,
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    expect(screen.getByRole('alert')).toHaveTextContent('Simulation failed: Solver unavailable');
    expect(screen.getByRole('alert')).toHaveTextContent('Showing baseline data, not simulated results');
    expect(screen.getByText('Baseline data — simulation unavailable')).toBeInTheDocument();
  });
});
