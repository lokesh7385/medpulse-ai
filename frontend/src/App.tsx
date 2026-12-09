import { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertCircle,
  Bot,
  LayoutGrid,
  LogOut,
  Sliders,
  Truck,
} from 'lucide-react';
import { api, ApiError } from './api/client';
import { ExpiryView } from './components/ExpiryView';
import { LoginGate } from './components/LoginGate';
import { MatrixView } from './components/MatrixView';
import { OpsView } from './components/OpsView';
import { RedistributionView } from './components/RedistributionView';
import { SimulatorView } from './components/SimulatorView';
import type {
  AuditLogEntry,
  Facility,
  Medicine,
  NetworkSnapshot,
  SimulationQuery,
  TransferProposalRecord,
  UserProfile,
} from './types/supply';

const ForecastDrawer = lazy(() =>
  import('./components/ForecastDrawer').then((module) => ({ default: module.ForecastDrawer })),
);

type TabKey = 'matrix' | 'redistribution' | 'expiry' | 'simulator' | 'ops';

const BASELINE_SIM: SimulationQuery = {
  demand_multiplier: 1.0,
  lead_time_delta_days: 0,
  max_transit_distance_km: 250,
};

const TABS: { key: TabKey; label: string; Icon: typeof LayoutGrid }[] = [
  { key: 'matrix', label: 'Command Matrix', Icon: LayoutGrid },
  { key: 'redistribution', label: 'Redistribution & POs', Icon: Truck },
  { key: 'expiry', label: 'Expiry Radar', Icon: AlertCircle },
  { key: 'simulator', label: 'What-If Simulator', Icon: Sliders },
  { key: 'ops', label: 'Ops & AI', Icon: Bot },
];

export default function App() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [authChecked, setAuthChecked] = useState(false);

  const [tab, setTab] = useState<TabKey>('matrix');
  const [snapshot, setSnapshot] = useState<NetworkSnapshot | null>(null);
  const [proposals, setProposals] = useState<TransferProposalRecord[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);
  const [sim, setSim] = useState<SimulationQuery>({
    demand_multiplier: 1.0,
    lead_time_delta_days: 0,
    max_transit_distance_km: 250,
  });

  const [selectedCell, setSelectedCell] = useState<{
    facility: Facility;
    medicine: Medicine;
  } | null>(null);
  const [banner, setBanner] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);
  const [switching, setSwitching] = useState(false);

  const loadBootstrap = useCallback(async () => {
    try {
      const me = await api.me();
      setUser(me);
    } catch {
      setUser(null);
    } finally {
      setAuthChecked(true);
    }
  }, []);

  const refreshData = useCallback(async () => {
    if (!user) return;
    try {
      const [snap, trs, logs] = await Promise.all([
        api.snapshot(),
        api.transfers(),
        api.auditLogs(),
      ]);
      setSnapshot(snap);
      setProposals(trs);
      setAuditLogs(logs);
    } catch (err: unknown) {
      if (err instanceof ApiError && err.status === 401) {
        setUser(null);
      } else {
        setBanner({
          kind: 'err',
          text: err instanceof Error ? err.message : 'Failed to load network intelligence',
        });
      }
    }
  }, [user]);

  useEffect(() => {
    void loadBootstrap();
  }, [loadBootstrap]);

  useEffect(() => {
    if (user) void refreshData();
  }, [user, refreshData]);

  useEffect(() => {
    const active = TABS.find((t) => t.key === tab);
    document.title = active
      ? `${active.label} — MedPulse AI`
      : 'MedPulse AI — Medicine Supply Intelligence';
  }, [tab]);

  async function handleScenarioSwitch(scenario: 'benchmark_abc' | 'regional_network') {
    setSwitching(true);
    setBanner(null);
    try {
      await api.switchScenario(scenario);
      await refreshData();
      setBanner({
        kind: 'ok',
        text: `Switched dataset to ${scenario === 'benchmark_abc' ? '3-Facility Benchmark' : 'Regional Network (8x12)'}.`,
      });
    } catch (err: unknown) {
      setBanner({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Scenario switch requires Coordinator or Admin role',
      });
    } finally {
      setSwitching(false);
    }
  }

  async function handleLogout() {
    await api.logout();
    setUser(null);
    setSnapshot(null);
  }

  if (!authChecked) {
    return (
      <div role="status" className="flex min-h-screen items-center justify-center text-sm text-slate-600">
        Initializing MedPulse AI...
      </div>
    );
  }

  if (!user) {
    return <LoginGate onAuthenticated={setUser} />;
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:start-4 focus:top-4 focus:z-50 focus:rounded-lg focus:bg-sky-700 focus:px-4 focus:py-2 focus:text-xs focus:font-semibold focus:text-white focus:shadow-lg"
      >
        Skip to main content
      </a>

      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex min-w-0 items-center gap-2.5">
            <Activity className="h-6 w-6 shrink-0 text-sky-700" aria-hidden="true" />
            <div className="min-w-0">
              <h1 className="text-base font-bold leading-tight text-slate-900">MedPulse AI</h1>
              <p className="text-[11px] text-slate-600">
                Predictive Medicine Supply &amp; MILP Redistribution
              </p>
            </div>
          </div>

          {/* Workspace Mode & Scenario Toggle */}
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            {user.workspace === 'demo' ? (
              <div role="group" aria-label="Dataset scenario selector" className="inline-flex flex-wrap rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs">
                <button
                  type="button"
                  disabled={switching}
                  aria-pressed={snapshot?.scenario === 'benchmark_abc'}
                  onClick={() => void handleScenarioSwitch('benchmark_abc')}
                  className={`min-h-7 rounded-md px-2.5 py-1 font-semibold transition ${
                    snapshot?.scenario === 'benchmark_abc'
                      ? 'bg-white text-slate-900 shadow-xs'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  3-Facility Benchmark
                </button>
                <button
                  type="button"
                  disabled={switching}
                  aria-pressed={snapshot?.scenario === 'regional_network'}
                  onClick={() => void handleScenarioSwitch('regional_network')}
                  className={`min-h-7 rounded-md px-2.5 py-1 font-semibold transition ${
                    snapshot?.scenario === 'regional_network'
                      ? 'bg-white text-slate-900 shadow-xs'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  Regional Network (8x12)
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setTab('ops')}
                className="inline-flex min-h-7 items-center gap-1.5 rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1 text-xs font-bold text-emerald-900 hover:bg-emerald-100"
              >
                REAL DATA WORKSPACE • Upload / Manage
              </button>
            )}

            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs">
              <span className="font-semibold text-slate-800">{user.username}</span>
              <span className="rounded bg-sky-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-sky-900">
                {user.role}
              </span>
              <span
                className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase ${
                  user.workspace === 'real'
                    ? 'bg-emerald-100 text-emerald-900'
                    : 'bg-slate-200 text-slate-800'
                }`}
              >
                {user.workspace}
              </span>
              <button
                type="button"
                onClick={() => void handleLogout()}
                aria-label="Sign out"
                className="ms-1 inline-flex min-h-7 min-w-7 items-center justify-center rounded-md p-1.5 text-slate-600 hover:bg-slate-200/70 hover:text-slate-900"
              >
                <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          </div>
        </div>

        {/* 5-View Navigation Bar */}
        <nav aria-label="Primary views" className="mx-auto flex max-w-7xl gap-1 overflow-x-auto px-4 pb-2">
          {TABS.map(({ key, label, Icon }) => {
            const active = tab === key;
            return (
              <button
                key={key}
                type="button"
                onClick={() => setTab(key)}
                aria-current={active ? 'page' : undefined}
                className={`inline-flex min-h-8 shrink-0 items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  active
                    ? 'bg-sky-700 text-white'
                    : 'text-slate-700 hover:bg-slate-100 hover:text-slate-950'
                }`}
              >
                <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                {label}
              </button>
            );
          })}
        </nav>
      </header>

      <main id="main-content" tabIndex={-1} className="mx-auto max-w-7xl px-4 py-6 outline-none">
        <div
          role={banner?.kind === 'err' ? 'alert' : 'status'}
          aria-live={banner?.kind === 'err' ? 'assertive' : 'polite'}
          className={
            banner
              ? `mb-4 flex items-center justify-between gap-3 rounded-lg border px-4 py-2.5 text-xs font-medium ${
                  banner.kind === 'err'
                    ? 'border-rose-300 bg-rose-50 text-rose-900'
                    : 'border-emerald-300 bg-emerald-50 text-emerald-900'
                }`
              : 'sr-only'
          }
        >
          <span>{banner?.text ?? ''}</span>
          {banner && (
            <button
              type="button"
              onClick={() => setBanner(null)}
              className="ms-3 min-h-7 shrink-0 rounded px-2 font-bold hover:underline"
            >
              Dismiss
            </button>
          )}
        </div>

        {!snapshot ? (
          <div role="status" className="py-16 text-center text-sm text-slate-600">
            Computing FEFO forecasts &amp; MILP optimization...
          </div>
        ) : (
          <>
            {tab === 'matrix' && (
              <MatrixView
                snapshot={snapshot}
                canEditReal={user.workspace === 'real' && user.role !== 'VIEWER'}
                onSelectCell={(facility, medicine) => setSelectedCell({ facility, medicine })}
                onGoToTransfers={() => setTab('redistribution')}
                onDataMutated={(msg) => {
                  setBanner({ kind: 'ok', text: msg });
                  void refreshData();
                }}
                onError={(msg) => setBanner({ kind: 'err', text: msg })}
              />
            )}
            {tab === 'redistribution' && (
              <RedistributionView
                snapshot={snapshot}
                proposals={proposals}
                user={user}
                onMutated={(msg) => {
                  setBanner({ kind: 'ok', text: msg });
                  void refreshData();
                }}
                onError={(msg) => setBanner({ kind: 'err', text: msg })}
              />
            )}
            {tab === 'expiry' && (
              <ExpiryView
                snapshot={snapshot}
                onGoToTransfers={() => setTab('redistribution')}
              />
            )}
            {tab === 'simulator' && (
              <SimulatorView baseline={snapshot} sim={sim} onChangeSim={setSim} />
            )}
            {tab === 'ops' && (
              <OpsView
                user={user}
                facilities={snapshot.facilities}
                medicines={snapshot.medicines}
                auditLogs={auditLogs}
                sim={BASELINE_SIM}
                onDataMutated={(msg) => {
                  setBanner({ kind: 'ok', text: msg });
                  void refreshData();
                }}
                onError={(msg) => setBanner({ kind: 'err', text: msg })}
              />
            )}
          </>
        )}
      </main>

      {selectedCell && (
        <Suspense fallback={<div role="status" className="sr-only">Loading forecast details...</div>}>
          <ForecastDrawer
            facility={selectedCell.facility}
            medicine={selectedCell.medicine}
            sim={BASELINE_SIM}
            onClose={() => setSelectedCell(null)}
          />
        </Suspense>
      )}
    </div>
  );
}
