export type RiskLevel = 'CRITICAL' | 'HIGH' | 'MODERATE' | 'SAFE';
export type UserRole = 'ADMIN' | 'SUPPLY_COORDINATOR' | 'PHARMACIST' | 'VIEWER';
export type WorkspaceMode = 'demo' | 'real';

export interface UserProfile {
  username: string;
  full_name: string;
  role: UserRole;
  workspace: WorkspaceMode;
  facility_id: number | null;
}

export interface DemoPersona {
  username: string;
  full_name: string;
  role: UserRole;
  workspace: WorkspaceMode;
  password: string;
}

export interface Facility {
  id: number;
  code: string;
  name: string;
  facility_type: string;
  latitude: number;
  longitude: number;
  has_cold_chain: boolean;
  storage_capacity_units: number;
}

export interface Medicine {
  id: number;
  code: string;
  name: string;
  category: string;
  unit_label: string;
  requires_cold_chain: boolean;
  criticality_tier: 'VITAL' | 'ESSENTIAL' | 'STANDARD';
  unit_cost: number;
  lead_time_days: number;
  min_order_qty: number;
  min_usable_shelf_life_days: number;
}

export interface Batch {
  id: number;
  facility_id: number;
  medicine_id: number;
  lot_number: string;
  quantity: number;
  expiry_date: string;
  received_date: string;
}

export interface ForecastSummary {
  facility_id: number;
  medicine_id: number;
  method: string;
  daily_demand_mean: number;
  demand_std: number;
  safety_stock: number;
  total_on_hand: number;
  incoming_pipeline: number;
  outgoing_pipeline: number;
  effective_stock: number;
  days_until_stockout: number;
  projected_stockout_date: string | null;
  risk_level: RiskLevel;
  demand_spike_pct: number;
}

export interface DailyForecastPoint {
  day_offset: number;
  date: string;
  predicted_demand: number;
  lower_bound: number;
  upper_bound: number;
  projected_usable_stock: number;
  expired_today: number;
}

export interface ForecastDetail {
  forecast: ForecastSummary;
  daily_curve: DailyForecastPoint[];
  batches: Batch[];
}

export interface ExpiryAssessment {
  batch_id: number;
  facility_id: number;
  medicine_id: number;
  lot_number: string;
  quantity: number;
  expiry_date: string;
  days_to_expiry: number;
  projected_consumed_before_expiry: number;
  at_risk_expiring_units: number;
  at_risk_value: number;
  action: 'REDISTRIBUTE_PRIORITY' | 'CONSUME_FIRST' | 'RETURN_OR_DISCOUNT' | 'HEALTHY';
}

export interface TransferRecommendation {
  source_facility_id: number;
  target_facility_id: number;
  medicine_id: number;
  batch_id: number;
  lot_number: string;
  expiry_date: string;
  quantity: number;
  distance_km: number;
  transit_days: number;
  transport_cost: number;
  expiry_units_saved: number;
  expiry_value_saved: number;
  donor_coverage_before: number;
  donor_coverage_after: number;
  target_coverage_before: number;
  target_coverage_after: number;
  priority_score: number;
  rationale: string;
}

export interface ProcurementRecommendation {
  facility_id: number;
  medicine_id: number;
  current_on_hand: number;
  net_post_redistribution_stock: number;
  reorder_point: number;
  target_stock: number;
  gross_order_qty: number;
  redistribution_offset_qty: number;
  recommended_order_qty: number;
  estimated_cost: number;
  cost_saved_via_redistribution: float;
  urgency: RiskLevel;
  rationale: string;
}

type float = number;

export interface CausalExplanation {
  scope: string;
  entity_key: string;
  headline: string;
  why_happening: string;
  affected_facilities: string[];
  recommended_actions: string[];
  quantified_impact: string;
  confidence_score: number;
}

export interface NetworkKpis {
  critical_shortages: number;
  high_risk_shortages: number;
  recommended_transfers: number;
  expiring_units_rescued: number;
  expiring_value_rescued: number;
  procurement_savings: number;
  total_net_procurement_cost: number;
  solve_time_ms: number;
}

export interface NetworkSnapshot {
  workspace: WorkspaceMode;
  scenario: 'benchmark_abc' | 'regional_network' | 'real_data';
  reference_date: string;
  kpis: NetworkKpis;
  facilities: Facility[];
  medicines: Medicine[];
  batches: Batch[];
  forecasts: ForecastSummary[];
  expiry_assessments: ExpiryAssessment[];
  transfers: TransferRecommendation[];
  procurements: ProcurementRecommendation[];
  explanations: CausalExplanation[];
}

export interface TransferProposalRecord {
  id: number;
  source_facility_id: number;
  target_facility_id: number;
  medicine_id: number;
  batch_id: number;
  lot_number: string;
  expiry_date: string;
  quantity: number;
  status: string;
  distance_km: number;
  transit_days: number;
  transport_cost: number;
  expiry_units_saved: number;
  rationale: string;
  created_by: string;
  reviewed_by: string | null;
  created_at: string;
}

export interface AuditLogEntry {
  id: number;
  actor_username: string;
  actor_role: string;
  action: string;
  entity_type: string;
  entity_id: string;
  details_json: string;
  created_at: string;
}

export interface CopilotAnswer {
  answer: string;
  evidence: string[];
  mode: string;
}

export interface SimulationQuery {
  demand_multiplier: number;
  lead_time_delta_days: number;
  max_transit_distance_km: number;
}
