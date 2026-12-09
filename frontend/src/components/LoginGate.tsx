import { useState, type FormEvent } from 'react';
import { Activity, Lock, UserPlus } from 'lucide-react';
import { api } from '../api/client';
import type { UserProfile } from '../types/supply';

interface Props {
  onAuthenticated: (user: UserProfile) => void;
}

export function LoginGate({ onAuthenticated }: Props) {
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [username, setUsername] = useState('');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const user =
        mode === 'login'
          ? await api.login(username, password)
          : await api.register(username, fullName, password);
      onAuthenticated(user);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Authentication failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-100 p-4">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-lg">
        <div className="flex items-center gap-2.5 text-sky-800">
          <Activity className="h-6 w-6" aria-hidden="true" />
          <h1 className="text-xl font-bold text-slate-900">MedPulse AI</h1>
        </div>
        <p className="mt-1 text-sm text-slate-600">
          AI-Powered Medicine Supply & Redistribution Command Center
        </p>

        <div role="group" aria-label="Authentication mode" className="mt-4 grid grid-cols-2 rounded-lg border border-slate-200 bg-slate-100 p-1 text-xs font-semibold">
          <button
            type="button"
            aria-pressed={mode === 'login'}
            onClick={() => {
              setMode('login');
              setError(null);
            }}
            className={`min-h-8 rounded-md py-1.5 transition ${
              mode === 'login' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600'
            }`}
          >
            Sign In
          </button>
          <button
            type="button"
            aria-pressed={mode === 'register'}
            onClick={() => {
              setMode('register');
              setError(null);
            }}
            className={`min-h-8 rounded-md py-1.5 transition ${
              mode === 'register' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600'
            }`}
          >
            New Account (Real Data)
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-3">
          {mode === 'register' && (
            <div>
              <label htmlFor="reg-fullname" className="block text-xs font-semibold text-slate-700">
                Full Name / Organization
              </label>
              <input
                id="reg-fullname"
                name="fullName"
                type="text"
                autoComplete="name"
                required
                minLength={2}
                placeholder="e.g. City Hospital Supply Team"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          )}

          <div>
            <label htmlFor="login-user" className="block text-xs font-semibold text-slate-700">
              Username
            </label>
            <input
              id="login-user"
              name="username"
              type="text"
              autoComplete="username"
              required
              placeholder={mode === 'login' ? 'e.g. coordinator, admin, or your username' : 'e.g. metro_hospital'}
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label htmlFor="login-pass" className="block text-xs font-semibold text-slate-700">
              Password
            </label>
            <input
              id="login-pass"
              name="password"
              type="password"
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              required
              minLength={mode === 'register' ? 6 : 4}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>

          <p className="rounded-lg bg-slate-50 px-3 py-2 text-[11px] text-slate-600">
            {mode === 'register'
              ? 'New accounts open in the isolated Real Data Workspace where you can upload your own facilities, inventory batches, and consumption CSVs.'
              : 'Demo personas (coordinator, pharmacist_a, viewer) use sandbox data. Admin and new user accounts access your Real Data Workspace.'}
          </p>

          {error && (
            <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={busy}
            className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-sky-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-sky-800 disabled:opacity-50"
          >
            {mode === 'login' ? (
              <Lock className="h-4 w-4" aria-hidden="true" />
            ) : (
              <UserPlus className="h-4 w-4" aria-hidden="true" />
            )}
            {busy ? 'Authenticating...' : mode === 'login' ? 'Sign In' : 'Create Account & Enter Real Workspace'}
          </button>
        </form>
      </div>
    </main>
  );
}
