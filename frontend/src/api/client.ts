import type {
  AuditLogEntry,
  CopilotAnswer,
  DemoPersona,
  ForecastDetail,
  NetworkSnapshot,
  ProcurementRecommendation,
  SimulationQuery,
  TransferProposalRecord,
  TransferRecommendation,
  UserProfile,
} from '../types/supply';

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: 'include',
    headers: {
      ...(init?.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
      ...init?.headers,
    },
    ...init,
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // ignore non-json error bodies
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export const api = {
  health: () => request<{ status: string; demo_mode: boolean }>('/api/v1/health'),
  me: () => request<UserProfile>('/api/v1/auth/me'),
  login: (username: string, password: string) =>
    request<UserProfile>('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  register: (username: string, full_name: string, password: string) =>
    request<UserProfile>('/api/v1/auth/register', {
      method: 'POST',
      body: JSON.stringify({ username, full_name, password }),
    }),
  logout: () => request<{ status: string }>('/api/v1/auth/logout', { method: 'POST' }),
  demoPersonas: () => request<DemoPersona[]>('/api/v1/auth/demo-personas'),

  snapshot: (sim?: Partial<SimulationQuery>, signal?: AbortSignal) => {
    const qs = new URLSearchParams();
    if (sim?.demand_multiplier !== undefined)
      qs.set('demand_multiplier', String(sim.demand_multiplier));
    if (sim?.lead_time_delta_days !== undefined)
      qs.set('lead_time_delta_days', String(sim.lead_time_delta_days));
    if (sim?.max_transit_distance_km !== undefined)
      qs.set('max_transit_distance_km', String(sim.max_transit_distance_km));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request<NetworkSnapshot>(`/api/v1/intelligence/snapshot${suffix}`, { signal });
  },

  forecastDetail: (
    facilityId: number,
    medicineId: number,
    sim?: Partial<SimulationQuery>,
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams();
    if (sim?.demand_multiplier !== undefined)
      qs.set('demand_multiplier', String(sim.demand_multiplier));
    if (sim?.lead_time_delta_days !== undefined)
      qs.set('lead_time_delta_days', String(sim.lead_time_delta_days));
    if (sim?.max_transit_distance_km !== undefined)
      qs.set('max_transit_distance_km', String(sim.max_transit_distance_km));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request<ForecastDetail>(
      `/api/v1/intelligence/forecast/${facilityId}/${medicineId}${suffix}`,
      { signal },
    );
  },

  copilot: (question: string, sim?: SimulationQuery) =>
    request<CopilotAnswer>('/api/v1/intelligence/copilot', {
      method: 'POST',
      body: JSON.stringify({ question, ...sim }),
    }),

  transfers: () => request<TransferProposalRecord[]>('/api/v1/transfers'),

  proposeTransfer: (rec: TransferRecommendation) =>
    request<TransferProposalRecord>('/api/v1/transfers/propose', {
      method: 'POST',
      body: JSON.stringify({
        source_facility_id: rec.source_facility_id,
        target_facility_id: rec.target_facility_id,
        medicine_id: rec.medicine_id,
        batch_id: rec.batch_id,
        quantity: rec.quantity,
        rationale: rec.rationale,
        expiry_units_saved: rec.expiry_units_saved,
      }),
    }),

  approveRecommendation: (rec: TransferRecommendation) =>
    request<TransferProposalRecord>('/api/v1/transfers/approve-recommendation', {
      method: 'POST',
      body: JSON.stringify({
        source_facility_id: rec.source_facility_id,
        target_facility_id: rec.target_facility_id,
        medicine_id: rec.medicine_id,
        batch_id: rec.batch_id,
        quantity: rec.quantity,
        rationale: rec.rationale,
        expiry_units_saved: rec.expiry_units_saved,
      }),
    }),

  approveTransfer: (id: number) =>
    request<TransferProposalRecord>(`/api/v1/transfers/${id}/approve`, {
      method: 'POST',
      body: JSON.stringify({ execute_immediately: true }),
    }),

  rejectTransfer: (id: number, reason: string) =>
    request<TransferProposalRecord>(`/api/v1/transfers/${id}/reject`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),

  approveProcurement: (rec: ProcurementRecommendation) =>
    request<{ id: number }>('/api/v1/procurement/approve', {
      method: 'POST',
      body: JSON.stringify({
        facility_id: rec.facility_id,
        medicine_id: rec.medicine_id,
        recommended_qty: rec.recommended_order_qty,
        estimated_cost: rec.estimated_cost,
        urgency: rec.urgency,
        rationale: rec.rationale,
      }),
    }),

  switchScenario: (scenario: 'benchmark_abc' | 'regional_network') =>
    request<{ scenario: string }>('/api/v1/scenarios/switch', {
      method: 'POST',
      body: JSON.stringify({ scenario }),
    }),

  importCsv: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<{ rows_imported: number }>('/api/v1/ingestion/csv', {
      method: 'POST',
      body: fd,
    });
  },

  importConsumptionCsv: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<{ rows_imported: number }>('/api/v1/ingestion/consumption-csv', {
      method: 'POST',
      body: fd,
    });
  },

  createRealFacility: (payload: {
    code: string;
    name: string;
    facility_type: 'HOSPITAL' | 'CLINIC' | 'DEPOT';
    latitude: number;
    longitude: number;
    has_cold_chain: boolean;
    storage_capacity_units: number;
  }) =>
    request<{ id: number; code: string }>('/api/v1/real/facilities', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  createRealMedicine: (payload: {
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
  }) =>
    request<{ id: number; code: string }>('/api/v1/real/medicines', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  createRealBatch: (payload: {
    facility_id: number;
    medicine_id: number;
    lot_number: string;
    quantity: number;
    expiry_date: string;
  }) =>
    request<{ id: number }>('/api/v1/real/batches', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  createRealConsumption: (payload: {
    facility_id: number;
    medicine_id: number;
    date: string;
    units_consumed: number;
  }) =>
    request<{ status: string }>('/api/v1/real/consumption', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  resetRealWorkspace: () =>
    request<{ status: string }>('/api/v1/real/reset', {
      method: 'POST',
    }),

  auditLogs: () => request<AuditLogEntry[]>('/api/v1/audit-logs?limit=60'),
};
