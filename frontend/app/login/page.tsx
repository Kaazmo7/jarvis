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
    <main className="min-h-screen flex items-center justify-center">
      <div className="w-full max-w-sm space-y-5 px-4 font-hudmono">
        <div className="boot-in flex justify-center">
          <div className="holo-projector holo-float mb-9">
            <div className="orb-glow rounded-full">
              <JarvisOrb state={loading ? "thinking" : "idle"} analyser={null} size={150} />
            </div>
          </div>
        </div>

        <div className="boot-in boot-in-delay-1 text-center">
          <h1 className="font-orbitron holo-chroma holo-glitch text-3xl tracking-widest text-cyan-400">JARVIS</h1>
          <p className="text-cyan-700 text-xs mt-1.5 tracking-[0.3em] uppercase">personal AI assistant</p>
        </div>

        <form
          onSubmit={handleSubmit}
          className="boot-in boot-in-delay-2 holo-panel holo-brackets space-y-3 p-5"
        >
          <p className="text-[10px] text-cyan-600 uppercase tracking-[0.25em]">// Identity verification</p>
          {firstRun && (
            <p className="text-[11px] text-cyan-300/90 leading-relaxed">
              First time? The default login (<span className="text-cyan-200">admin</span> /{" "}
              <span className="text-cyan-200">changeme</span>) is filled in below — just Authenticate,
              and you’ll set your own password next.
            </p>
          )}
          <input
            type="text"
            placeholder="Username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            className="w-full bg-cyan-950/25 border border-cyan-900/50 rounded-sm px-4 py-3 text-sm text-cyan-100 outline-none focus:border-cyan-400/70 focus:shadow-[0_0_12px_rgba(56,189,248,0.25)] placeholder-cyan-800 transition-all"
            required
          />
          <input
            type="password"
            placeholder="Password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="w-full bg-cyan-950/25 border border-cyan-900/50 rounded-sm px-4 py-3 text-sm text-cyan-100 outline-none focus:border-cyan-400/70 focus:shadow-[0_0_12px_rgba(56,189,248,0.25)] placeholder-cyan-800 transition-all"
            required
          />
          <input
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            placeholder="Authenticator code (if enabled)"
            value={totp}
            onChange={(e) => setTotp(e.target.value)}
            className="w-full bg-cyan-950/25 border border-cyan-900/50 rounded-sm px-4 py-3 text-sm text-cyan-100 outline-none focus:border-cyan-400/70 focus:shadow-[0_0_12px_rgba(56,189,248,0.25)] placeholder-cyan-800 transition-all"
          />
          {error && <p className="text-red-400 glow-text-amber text-xs text-center uppercase tracking-wide">{error}</p>}
          <button
            type="submit"
            disabled={loading}
            className="holo-sweep w-full bg-cyan-500/20 hover:bg-cyan-400/30 disabled:opacity-40 border border-cyan-300/60 shadow-[0_0_16px_rgba(56,189,248,0.25)] rounded-sm py-3 text-sm font-medium text-cyan-100 uppercase tracking-[0.25em] transition-colors cursor-pointer"
          >
            {loading ? "Authenticating..." : "Authenticate"}
          </button>
        </form>
      </div>
    </main>
  );
}
