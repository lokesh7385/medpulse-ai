import { useState, type FormEvent } from 'react';
import { Activity, Lock } from 'lucide-react';
import { api } from '../api/client';
import type { UserProfile } from '../types/supply';

interface Props {
  onAuthenticated: (user: UserProfile) => void;
}

export function LoginGate({ onAuthenticated }: Props) {
  const [username, setUsername] = useState('coordinator');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function doLogin(u: string, p: string) {
    setBusy(true);
    setError(null);
    try {
      const user = await api.login(u, p);
      onAuthenticated(user);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Login failed');
    } finally {
      setBusy(false);
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    void doLogin(username, password);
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

        <form onSubmit={handleSubmit} className="mt-5 space-y-3">
          <div>
            <label htmlFor="login-user" className="block text-xs font-semibold text-slate-700">
              Username
            </label>
            <input
              id="login-user"
              type="text"
              required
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
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>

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
            <Lock className="h-4 w-4" aria-hidden="true" />
            {busy ? 'Signing in...' : 'Sign In'}
          </button>
        </form>
      </div>
    </main>
  );
}
