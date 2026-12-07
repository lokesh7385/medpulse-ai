import { AlertTriangle, CheckCircle2, Clock, ShieldAlert } from 'lucide-react';
import type { RiskLevel } from '../types/supply';

const STYLES: Record<RiskLevel, { classes: string; label: string; Icon: typeof AlertTriangle }> = {
  CRITICAL: {
    classes: 'bg-rose-50 text-rose-800 border-rose-300',
    label: 'CRITICAL',
    Icon: ShieldAlert,
  },
  HIGH: {
    classes: 'bg-amber-50 text-amber-800 border-amber-300',
    label: 'HIGH RISK',
    Icon: AlertTriangle,
  },
  MODERATE: {
    classes: 'bg-sky-50 text-sky-800 border-sky-300',
    label: 'MODERATE',
    Icon: Clock,
  },
  SAFE: {
    classes: 'bg-emerald-50 text-emerald-800 border-emerald-300',
    label: 'SAFE',
    Icon: CheckCircle2,
  },
};

export function RiskBadge({ risk, compact = false }: { risk: RiskLevel; compact?: boolean }) {
  const { classes, label, Icon } = STYLES[risk];
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-semibold ${classes}`}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>{compact ? risk : label}</span>
    </span>
  );
}
