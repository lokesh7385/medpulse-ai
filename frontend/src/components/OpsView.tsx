import { useRef, useState, type ChangeEvent, type FormEvent } from 'react';
import { Bot, Download, FileSpreadsheet, History, Send, Upload } from 'lucide-react';
import { api } from '../api/client';
import type {
  AuditLogEntry,
  CopilotAnswer,
  Facility,
  Medicine,
  SimulationQuery,
  UserProfile,
} from '../types/supply';
import { RealDataPanel } from './RealDataPanel';

interface Props {
  user: UserProfile;
  facilities: Facility[];
  medicines: Medicine[];
  auditLogs: AuditLogEntry[];
  sim: SimulationQuery;
  onDataMutated: (msg: string) => void;
  onError: (msg: string) => void;
}

const SAMPLE_PROMPTS = [
  'Why is Facility A running out of Medicine X?',
  'Which lots are expiring soon?',
  'How much procurement money did redistribution save?',
];

export function OpsView({
  user,
  facilities,
  medicines,
  auditLogs,
  sim,
  onDataMutated,
  onError,
}: Props) {
  const [question, setQuestion] = useState('');
  const [qaResult, setQaResult] = useState<CopilotAnswer | null>(null);
  const [qaLoading, setQaLoading] = useState(false);
  const [auditFilter, setAuditFilter] = useState('');
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  async function askQuestion(q: string) {
    if (!q.trim()) return;
    setQuestion(q);
    setQaLoading(true);
    try {
      const res = await api.copilot(q, sim);
      setQaResult(res);
    } catch (err: unknown) {
      onError(err instanceof Error ? err.message : 'Copilot query failed');
    } finally {
      setQaLoading(false);
    }
  }

  function handleAskSubmit(e: FormEvent) {
    e.preventDefault();
    void askQuestion(question);
  }

  async function handleCsvUpload(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    try {
      const res = await api.importCsv(file);
      onDataMutated(`Imported ${res.rows_imported} batch rows from ${file.name}.`);
    } catch (err: unknown) {
      onError(err instanceof Error ? err.message : 'CSV import failed');
    } finally {
      setUploading(false);
      e.target.value = '';
    }
  }

  const filteredLogs = auditLogs.filter((l) => {
    const q = auditFilter.toLowerCase();
    return (
      !q ||
      l.action.toLowerCase().includes(q) ||
      l.actor_username.toLowerCase().includes(q) ||
      l.details_json.toLowerCase().includes(q)
    );
  });

  return (
    <div className="space-y-6">
      {user.workspace === 'real' && (
        <RealDataPanel
          facilities={facilities}
          medicines={medicines}
          canEdit={user.role !== 'VIEWER'}
          onDataMutated={onDataMutated}
          onError={onError}
        />
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
      {/* Offline Supply-Chain Q&A Copilot */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
          <Bot className="h-5 w-5 text-sky-700" aria-hidden="true" />
          Supply-Chain Decision Copilot (Offline Causal Q&A)
        </h2>
        <p className="mt-1 text-xs text-slate-600">
          Queries live FEFO forecasts, MILP transfers, expiry lots, and procurement plans deterministically.
        </p>

        <div className="mt-3 flex flex-wrap gap-1.5">
          {SAMPLE_PROMPTS.map((p) => (
            <button
              key={p}
              type="button"
              onClick={() => void askQuestion(p)}
              className="rounded-full border border-sky-200 bg-sky-50 px-2.5 py-1 text-[11px] font-medium text-sky-900 hover:bg-sky-100"
            >
              {p}
            </button>
          ))}
        </div>

        <form onSubmit={handleAskSubmit} className="mt-3 flex gap-2">
          <label htmlFor="copilot-input" className="sr-only">
            Ask a supply-chain question
          </label>
          <input
            id="copilot-input"
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask about shortages, expiring lots, or transfer rationale..."
            className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
          <button
            type="submit"
            disabled={qaLoading}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-700 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-800 disabled:opacity-50"
          >
            <Send className="h-3.5 w-3.5" aria-hidden="true" />
            {qaLoading ? 'Analyzing...' : 'Ask'}
          </button>
        </form>

        {qaResult && (
          <div role="status" aria-live="polite" className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-3.5 text-xs">
            <pre className="whitespace-pre-wrap font-sans leading-relaxed text-slate-800">
              {qaResult.answer}
            </pre>
            {qaResult.evidence.length > 0 && (
              <div className="mt-2.5 flex flex-wrap gap-1.5">
                {qaResult.evidence.map((ev) => (
                  <span key={ev} className="rounded bg-white px-2 py-0.5 font-mono text-[11px] text-slate-700 border border-slate-200">
                    {ev}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}
      </section>

      {/* CSV Ingestion & RBAC Persona Switcher */}
      <div className="space-y-6">
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
            <FileSpreadsheet className="h-5 w-5 text-emerald-700" aria-hidden="true" />
            Inventory CSV Ingestion & Export
          </h2>
          <p className="mt-1 text-xs text-slate-600">
            Required columns: <code className="break-all rounded bg-slate-100 px-1">facility_code,medicine_code,lot_number,quantity,expiry_date</code> (max 2 MB, formula-injection protected).
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv,text/csv"
              onChange={handleCsvUpload}
              disabled={uploading || user.role === 'VIEWER'}
              aria-label="Upload inventory batch CSV file"
              className="hidden"
            />
            <button
              type="button"
              disabled={uploading || user.role === 'VIEWER'}
              onClick={() => fileInputRef.current?.click()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-3.5 py-2 text-xs font-semibold text-white hover:bg-emerald-800 disabled:cursor-not-allowed disabled:opacity-45"
            >
              <Upload className="h-3.5 w-3.5" aria-hidden="true" />
              {uploading ? 'Importing...' : 'Upload Batch CSV'}
            </button>
            <a
              href="/api/v1/ingestion/export/transfers.csv"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              Export Transfers CSV
            </a>
          </div>
        </section>
      </div>

      {/* Immutable Audit Log */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs lg:col-span-2">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
            <History className="h-5 w-5 text-slate-700" aria-hidden="true" />
            Immutable Audit Trail ({filteredLogs.length})
          </h2>
          <input
            type="search"
            value={auditFilter}
            onChange={(e) => setAuditFilter(e.target.value)}
            placeholder="Filter by action or actor..."
            aria-label="Filter audit logs"
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
          />
        </div>
        <div className="mt-3 max-h-72 overflow-y-auto overscroll-contain">
          <table className="min-w-full divide-y divide-slate-200 text-xs">
            <thead className="bg-slate-50 text-start font-semibold text-slate-700">
              <tr>
                <th className="px-3 py-2">Timestamp</th>
                <th className="px-3 py-2">Actor (Role)</th>
                <th className="px-3 py-2">Action</th>
                <th className="px-3 py-2">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filteredLogs.map((log) => (
                <tr key={log.id}>
                  <td className="px-3 py-2 font-mono text-slate-600">
                    {new Date(log.created_at).toLocaleString()}
                  </td>
                  <td className="px-3 py-2 font-medium text-slate-900">
                    {log.actor_username} <span className="text-slate-600">({log.actor_role})</span>
                  </td>
                  <td className="px-3 py-2">
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-mono font-semibold text-slate-800">
                      {log.action}
                    </span>
                  </td>
                  <td className="px-3 py-2 font-mono text-[11px] text-slate-600">
                    {log.details_json}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      </div>
    </div>
  );
}
