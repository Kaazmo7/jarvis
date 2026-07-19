"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { getHealth, getSetupStatus, login } from "@/lib/api";
import JarvisOrb from "@/app/components/JarvisOrb";

export default function LoginPage() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [totp, setTotp] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [firstRun, setFirstRun] = useState(false);
  const router = useRouter();

  // Fresh, local install (default credentials) → hint + prefill the default
  // login so a brand-new user isn't stranded at an empty form with no clue.
  // The backend only sets setup_needed for local callers, never over the tunnel.
  useEffect(() => {
    getHealth()
      .then((h) => {
        if (h.setup_needed) {
          setFirstRun(true);
          setUsername((u) => u || "admin");
          setPassword((p) => p || "changeme");
        }
      })
      .catch(() => {});
  }, []);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const token = await login(username, password, totp || undefined);
      localStorage.setItem("token", token);
      // Kept for the Settings page's silent re-login after a password change.
      localStorage.setItem("username", username);
      // First run (default credentials still active) → onboarding wizard.
      const needsOnboarding = await getSetupStatus(token)
        .then((s) => s.needs_onboarding)
        .catch(() => false);
      router.replace(needsOnboarding ? "/setup" : "/");
    } catch (err) {
      // login() throws "Login failed" only when the server answered and said
      // no — anything else means the request never reached Jarvis (backend
      // down or still starting), which isn't the user's password's fault.
      setError(
        err instanceof Error && err.message === "Login failed"
          ? "Invalid username or password"
          : "Can't reach Jarvis — it may be off or still starting. Try again in a moment."
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="relative flex min-h-screen items-center justify-center overflow-hidden px-4 py-10">
      {/* Ambient stage light behind the orb — pure decoration. */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute left-1/2 top-[16%] h-80 w-80 -translate-x-1/2 rounded-full bg-cyan-500/[0.07] blur-3xl"
      />
      <div className="relative w-full max-w-sm space-y-6">
        <div className="flex justify-center">
          <div className="orb-glow rounded-full">
            <JarvisOrb state={loading ? "thinking" : "idle"} analyser={null} size={104} />
          </div>
        </div>

        <div className="text-center">
          <h1 className="font-orbitron text-xl font-semibold tracking-[0.3em] text-zinc-100">JARVIS</h1>
          <p className="mt-2 font-hudmono text-[11px] uppercase tracking-[0.2em] text-zinc-500">Personal AI assistant</p>
        </div>

        <form
          onSubmit={handleSubmit}
          className="surface-card space-y-3 p-5 shadow-2xl"
        >
          <p className="pb-1 text-sm font-medium text-zinc-200">Sign in</p>
          {firstRun && (
            <p className="rounded-lg border border-line bg-zinc-900 p-3 text-xs leading-relaxed text-zinc-400">
              First time? The default login (<span className="text-zinc-200">admin</span> /{" "}
              <span className="text-zinc-200">changeme</span>) is filled in below — just continue,
              and you’ll set your own password next.
            </p>
          )}
          <input
            type="text"
            placeholder="Username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            className="field-calm w-full px-4 py-3 text-sm"
            required
          />
          <input
            type="password"
            placeholder="Password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="field-calm w-full px-4 py-3 text-sm"
            required
          />
          <input
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            placeholder="Authenticator code (if enabled)"
            value={totp}
            onChange={(e) => setTotp(e.target.value)}
            className="field-calm w-full px-4 py-3 text-sm"
          />
          {error && <p className="text-center text-xs text-red-400">{error}</p>}
          <button
            type="submit"
            disabled={loading}
            className="button-primary w-full py-3 text-sm font-medium"
          >
            {loading ? "Signing in..." : "Continue"}
          </button>
        </form>
      </div>
    </main>
  );
}
