import { useRef, useState, type ChangeEvent, type FormEvent } from 'react';
import { Building2, Download, FileSpreadsheet, Pill, Plus, Trash2, Upload } from 'lucide-react';
import { api } from '../api/client';
import type { Facility, Medicine } from '../types/supply';
import { useModalFocus } from './useModalFocus';

interface Props {
  facilities: Facility[];
  medicines: Medicine[];
  canEdit: boolean;
  onDataMutated: (msg: string) => void;
  onError: (msg: string) => void;
}

export function RealDataPanel({ facilities, medicines, canEdit, onDataMutated, onError }: Props) {
  const batchFileRef = useRef<HTMLInputElement | null>(null);
  const consFileRef = useRef<HTMLInputElement | null>(null);
  const resetDialogRef = useRef<HTMLDivElement | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);
  useModalFocus(resetDialogRef, () => {
    if (!busy) setConfirmReset(false);
  }, confirmReset);

  // Quick manual add states
  const [facCode, setFacCode] = useState('');
  const [facName, setFacName] = useState('');
  const [facLat, setFacLat] = useState('12.97');
  const [facLon, setFacLon] = useState('77.59');

  const [medCode, setMedCode] = useState('');
  const [medName, setMedName] = useState('');
  const [medCost, setMedCost] = useState('18.5');

  const [batchFacId, setBatchFacId] = useState('');
  const [batchMedId, setBatchMedId] = useState('');
  const [lotNumber, setLotNumber] = useState('');
  const [batchQty, setBatchQty] = useState('25');
  const [expiryDate, setExpiryDate] = useState('2027-01-15');

  async function handleBatchCsv(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusy(true);
    try {
      const res = await api.importCsv(file);
      onDataMutated(`Uploaded ${res.rows_imported} real inventory batch rows from ${file.name}.`);
    } catch (err: unknown) {
      onError(err instanceof Error ? err.message : 'Batch CSV upload failed');
    } finally {
      setBusy(false);
      e.target.value = '';
    }
  }

  async function handleConsCsv(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusy(true);
    try {
      const res = await api.importConsumptionCsv(file);
      onDataMutated(`Uploaded ${res.rows_imported} daily consumption records from ${file.name}.`);
    } catch (err: unknown) {
      onError(err instanceof Error ? err.message : 'Consumption CSV upload failed');
    } finally {
      setBusy(false);
      e.target.value = '';
    }
  }

  async function handleAddFacility(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api.createRealFacility({
        code: facCode.trim().toUpperCase(),
        name: facName.trim(),
        facility_type: 'HOSPITAL',
        latitude: Number(facLat),
        longitude: Number(facLon),
        has_cold_chain: true,
        storage_capacity_units: 1000,
      });
      setFacCode('');
      setFacName('');
      onDataMutated(`Added facility ${facCode.toUpperCase()}.`);
    } catch (err: unknown) {
      onError(err instanceof Error ? err.message : 'Failed to add facility');
    } finally {
      setBusy(false);
    }
  }

  async function handleAddMedicine(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api.createRealMedicine({
        code: medCode.trim().toUpperCase(),
        name: medName.trim(),
        category: 'Essential',
        unit_label: 'units',
        requires_cold_chain: false,
        criticality_tier: 'VITAL',
        unit_cost: Number(medCost),
        lead_time_days: 5,
        min_order_qty: 10,
        min_usable_shelf_life_days: 5,
      });
      setMedCode('');
      setMedName('');
      onDataMutated(`Added medicine ${medCode.toUpperCase()}.`);
    } catch (err: unknown) {
      onError(err instanceof Error ? err.message : 'Failed to add medicine');
    } finally {
      setBusy(false);
    }
  }

  async function handleAddBatch(e: FormEvent) {
    e.preventDefault();
    const fId = Number(batchFacId || facilities[0]?.id);
    const mId = Number(batchMedId || medicines[0]?.id);
    if (!fId || !mId) return;
    setBusy(true);
    try {
      await api.createRealBatch({
        facility_id: fId,
        medicine_id: mId,
        lot_number: lotNumber.trim(),
        quantity: Number(batchQty),
        expiry_date: expiryDate,
      });
      setLotNumber('');
      onDataMutated('Added real inventory batch.');
    } catch (err: unknown) {
      onError(err instanceof Error ? err.message : 'Failed to add batch');
    } finally {
      setBusy(false);
    }
  }

  async function handleResetReal() {
    setBusy(true);
    try {
      await api.resetRealWorkspace();
      setConfirmReset(false);
      onDataMutated('Cleared all records from the Real Data Workspace.');
    } catch (err: unknown) {
      setConfirmReset(false);
      onError(err instanceof Error ? err.message : 'Reset failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-5 rounded-xl border border-emerald-200 bg-white p-5 shadow-xs">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 pb-4">
        <div>
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
            <FileSpreadsheet className="h-5 w-5 text-emerald-700" aria-hidden="true" />
            Real Data Ingestion & Workspace Manager
          </h2>
          <p className="mt-1 text-xs text-slate-600">
            Upload your own hospital inventory batches & daily consumption CSVs (missing facility/medicine codes are auto-registered), or add entries manually below.
          </p>
        </div>
        {facilities.length > 0 && canEdit && (
          <button
            type="button"
            disabled={busy}
            onClick={() => setConfirmReset(true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-800 hover:bg-rose-100"
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            Clear Real Data
          </button>
        )}
      </div>

      {/* CSV Upload & Template Downloads */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
          <div className="text-xs font-bold text-slate-900">1. Upload Inventory Batches CSV</div>
          <p className="mt-1 text-[11px] text-slate-600">
            Required: <code className="break-all rounded bg-white px-1">facility_code,medicine_code,lot_number,quantity,expiry_date</code> (+ optional <code className="rounded bg-white px-1">daily_consumption</code>, coordinates, costs).
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <input
              ref={batchFileRef}
              type="file"
              accept=".csv,text/csv"
              aria-label="Upload inventory batches CSV file"
              onChange={handleBatchCsv}
              className="hidden"
            />
            <button
              type="button"
              disabled={busy || !canEdit}
              onClick={() => batchFileRef.current?.click()}
              className="inline-flex min-h-8 items-center gap-1.5 rounded-lg bg-emerald-700 ps-3 pe-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
            >
              <Upload className="h-3.5 w-3.5 shrink-0" aria-hidden="true" /> Upload Batches CSV
            </button>
            <a
              href="/api/v1/ingestion/templates/batches.csv"
              className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
            >
              <Download className="h-3.5 w-3.5 shrink-0" aria-hidden="true" /> Template
            </a>
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
          <div className="text-xs font-bold text-slate-900">2. Upload Historical Consumption CSV</div>
          <p className="mt-1 text-[11px] text-slate-600">
            Required: <code className="break-all rounded bg-white px-1">facility_code,medicine_code,date,units_consumed</code> (ISO YYYY-MM-DD dates for Holt/EWMA/Croston forecasting).
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <input
              ref={consFileRef}
              type="file"
              accept=".csv,text/csv"
              aria-label="Upload consumption CSV file"
              onChange={handleConsCsv}
              className="hidden"
            />
            <button
              type="button"
              disabled={busy || !canEdit}
              onClick={() => consFileRef.current?.click()}
              className="inline-flex min-h-8 items-center gap-1.5 rounded-lg bg-sky-700 ps-3 pe-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-800 disabled:opacity-50"
            >
              <Upload className="h-3.5 w-3.5 shrink-0" aria-hidden="true" /> Upload Consumption CSV
            </button>
            <a
              href="/api/v1/ingestion/templates/consumption.csv"
              className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
            >
              <Download className="h-3.5 w-3.5 shrink-0" aria-hidden="true" /> Template
            </a>
          </div>
        </div>
      </div>

      {/* Quick Manual Forms */}
      {canEdit && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <form onSubmit={handleAddFacility} className="space-y-2 rounded-lg border border-slate-200 p-3 text-xs">
            <div className="flex items-center gap-1.5 font-bold text-slate-800">
              <Building2 className="h-3.5 w-3.5 shrink-0 text-sky-700" aria-hidden="true" /> Add Facility
            </div>
            <div className="grid grid-cols-2 gap-2">
              <input
                required
                aria-label="Facility code"
                placeholder="Code (HOSP-1)"
                value={facCode}
                onChange={(e) => setFacCode(e.target.value)}
                className="rounded-md border border-slate-300 px-2 py-1"
              />
              <input
                required
                aria-label="Facility name"
                placeholder="Name"
                value={facName}
                onChange={(e) => setFacName(e.target.value)}
                className="rounded-md border border-slate-300 px-2 py-1"
              />
              <input
                required
                aria-label="Facility latitude"
                type="number"
                step="0.0001"
                placeholder="Latitude"
                value={facLat}
                onChange={(e) => setFacLat(e.target.value)}
                className="rounded-md border border-slate-300 px-2 py-1 tabular-nums"
              />
              <input
                required
                aria-label="Facility longitude"
                type="number"
                step="0.0001"
                placeholder="Longitude"
                value={facLon}
                onChange={(e) => setFacLon(e.target.value)}
                className="rounded-md border border-slate-300 px-2 py-1 tabular-nums"
              />
            </div>
            <button
              type="submit"
              disabled={busy}
              className="inline-flex min-h-8 w-full items-center justify-center gap-1 rounded-md bg-slate-800 py-1.5 font-semibold text-white hover:bg-slate-900"
            >
              <Plus className="h-3.5 w-3.5 shrink-0" aria-hidden="true" /> Add Facility
            </button>
          </form>

          <form onSubmit={handleAddMedicine} className="space-y-2 rounded-lg border border-slate-200 p-3 text-xs">
            <div className="flex items-center gap-1.5 font-bold text-slate-800">
              <Pill className="h-3.5 w-3.5 shrink-0 text-emerald-700" aria-hidden="true" /> Add Medicine
            </div>
            <div className="grid grid-cols-2 gap-2">
              <input
                required
                aria-label="Medicine code"
                placeholder="Code (CEF-1G)"
                value={medCode}
                onChange={(e) => setMedCode(e.target.value)}
                className="rounded-md border border-slate-300 px-2 py-1"
              />
              <input
                required
                aria-label="Medicine name"
                placeholder="Medicine Name"
                value={medName}
                onChange={(e) => setMedName(e.target.value)}
                className="rounded-md border border-slate-300 px-2 py-1"
              />
              <input
                required
                aria-label="Medicine unit cost"
                type="number"
                step="0.01"
                min="0.01"
                placeholder="Unit Cost ($)"
                value={medCost}
                onChange={(e) => setMedCost(e.target.value)}
                className="col-span-2 rounded-md border border-slate-300 px-2 py-1 tabular-nums"
              />
            </div>
            <button
              type="submit"
              disabled={busy}
              className="inline-flex min-h-8 w-full items-center justify-center gap-1 rounded-md bg-slate-800 py-1.5 font-semibold text-white hover:bg-slate-900"
            >
              <Plus className="h-3.5 w-3.5 shrink-0" aria-hidden="true" /> Add Medicine
            </button>
          </form>

          <form onSubmit={handleAddBatch} className="space-y-2 rounded-lg border border-slate-200 p-3 text-xs">
            <div className="font-bold text-slate-800">Add Inventory Batch</div>
            <div className="grid grid-cols-2 gap-2">
              <select
                aria-label="Batch facility"
                value={batchFacId || facilities[0]?.id || ''}
                onChange={(e) => setBatchFacId(e.target.value)}
                disabled={facilities.length === 0}
                className="rounded-md border border-slate-300 px-2 py-1"
              >
                {facilities.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.code}
                  </option>
                ))}
              </select>
              <select
                aria-label="Batch medicine"
                value={batchMedId || medicines[0]?.id || ''}
                onChange={(e) => setBatchMedId(e.target.value)}
                disabled={medicines.length === 0}
                className="rounded-md border border-slate-300 px-2 py-1"
              >
                {medicines.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.code}
                  </option>
                ))}
              </select>
              <input
                required
                aria-label="Batch lot number"
                placeholder="Lot #"
                value={lotNumber}
                onChange={(e) => setLotNumber(e.target.value)}
                className="rounded-md border border-slate-300 px-2 py-1"
              />
              <input
                required
                aria-label="Batch quantity"
                type="number"
                min="1"
                placeholder="Qty"
                value={batchQty}
                onChange={(e) => setBatchQty(e.target.value)}
                className="rounded-md border border-slate-300 px-2 py-1 tabular-nums"
              />
              <input
                required
                aria-label="Batch expiry date"
                type="date"
                value={expiryDate}
                onChange={(e) => setExpiryDate(e.target.value)}
                className="col-span-2 rounded-md border border-slate-300 px-2 py-1 tabular-nums"
              />
            </div>
            <button
              type="submit"
              disabled={busy || facilities.length === 0 || medicines.length === 0}
              className="inline-flex min-h-8 w-full items-center justify-center gap-1 rounded-md bg-slate-800 py-1.5 font-semibold text-white hover:bg-slate-900 disabled:opacity-45"
            >
              <Plus className="h-3.5 w-3.5" /> Add Batch
            </button>
          </form>
        </div>
      )}

      {confirmReset && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4"
          role="alertdialog"
          aria-modal="true"
          aria-labelledby="reset-dialog-title"
          aria-describedby="reset-dialog-description"
          onClick={() => {
            if (!busy) setConfirmReset(false);
          }}
        >
          <div
            ref={resetDialogRef}
            tabIndex={-1}
            className="w-full max-w-md rounded-xl bg-white p-5 shadow-2xl"
            onClick={(event) => event.stopPropagation()}
          >
            <h2 id="reset-dialog-title" className="text-lg font-bold text-slate-900">Clear all real data?</h2>
            <p id="reset-dialog-description" className="mt-2 text-sm text-slate-700">
              This permanently removes every facility, medicine, inventory batch, and consumption record in the Real Data Workspace.
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => setConfirmReset(false)}
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleResetReal()}
                className="rounded-lg bg-rose-700 px-3 py-2 text-sm font-semibold text-white hover:bg-rose-800 disabled:opacity-50"
              >
                {busy ? 'Clearing...' : 'Clear all data'}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
