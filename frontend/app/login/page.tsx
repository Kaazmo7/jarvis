"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { login } from "@/lib/api";

export default function LoginPage() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const router = useRouter();

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const token = await login(username, password);
      localStorage.setItem("token", token);
      router.replace("/");
    } catch {
      setError("Invalid username or password");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="min-h-screen flex items-center justify-center bg-gray-950">
      <div className="w-full max-w-sm space-y-6 px-4 font-hudmono">
        <div className="text-center">
          <h1 className="font-orbitron glow-text text-3xl tracking-widest text-cyan-400">JARVIS</h1>
          <p className="text-cyan-700 text-xs mt-1.5 tracking-wide uppercase">personal AI assistant</p>
        </div>

        <form
          onSubmit={handleSubmit}
          className="hud-corner glow-border space-y-3 bg-gray-900/60 p-5 border border-cyan-900/40"
        >
          <input
            type="text"
            placeholder="Username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            className="w-full bg-gray-800/80 rounded-md px-4 py-3 text-sm text-cyan-100 outline-none focus:ring-1 focus:ring-cyan-400 placeholder-gray-500"
            required
          />
          <input
            type="password"
            placeholder="Password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="w-full bg-gray-800/80 rounded-md px-4 py-3 text-sm text-cyan-100 outline-none focus:ring-1 focus:ring-cyan-400 placeholder-gray-500"
            required
          />
          {error && <p className="text-red-400 text-xs text-center">{error}</p>}
          <button
            type="submit"
            disabled={loading}
            className="w-full bg-cyan-600 hover:bg-cyan-500 disabled:opacity-40 rounded-md py-3 text-sm font-medium text-white tracking-wide transition-colors cursor-pointer"
          >
            {loading ? "Signing in..." : "Sign in"}
          </button>
        </form>
      </div>
    </main>
  );
}
