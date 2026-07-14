"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  connectSpotify,
  getInstallStatus,
  getSetupConfig,
  getSetupStatus,
  listAudioDevices,
  login,
  pairTelegram,
  putSetupConfig,
  secureCredentials,
  startInstall,
  synthesizeSpeech,
  testIntegration,
  type AudioDevice,
  type InstallJob,
  type SetupField,
  type SetupStatus,
  type TestResult,
} from "@/lib/api";

const STEPS = ["Security", "Brain", "Email", "GitHub", "Spotify", "Telegram", "Voice & models"];

const CLAUDE_MODELS = [
  "claude-sonnet-4-6",
  "claude-sonnet-5",
  "claude-opus-4-8",
  "claude-haiku-4-5",
];

// Where each cloud provider hands out API keys — shown inline in the Brain step
// so the key field isn't a "paste something here, good luck" dead end.
// Human-readable provider names for the dropdown — "claude" etc. mean nothing
// to a non-technical first-time user.
const PROVIDER_LABEL: Record<string, string> = {
  claude: "Claude (recommended)",
  openai: "OpenAI (ChatGPT)",
  gemini: "Google Gemini",
  ollama: "Ollama — local, on this PC",
};

const PROVIDER_KEY_HELP: Record<string, { label: string; url: string }> = {
  claude: { label: "console.anthropic.com → API keys", url: "https://console.anthropic.com/settings/keys" },
  openai: { label: "platform.openai.com → API keys", url: "https://platform.openai.com/api-keys" },
  gemini: { label: "aistudio.google.com → Get API key", url: "https://aistudio.google.com/apikey" },
};

const INPUT_CLASS =
  "w-full bg-cyan-950/25 border border-cyan-900/50 rounded-sm px-3 py-2 text-sm text-cyan-100 outline-none focus:border-cyan-400/70 placeholder-cyan-800 transition-all";

const BUTTON_CLASS =
  "bg-cyan-500/20 hover:bg-cyan-400/30 disabled:opacity-40 border border-cyan-300/60 rounded-sm px-4 py-2 text-xs font-medium text-cyan-100 uppercase tracking-[0.2em] transition-colors cursor-pointer";

const SKIP_CLASS =
  "text-xs text-gray-500 hover:text-cyan-300 transition-colors uppercase tracking-wide cursor-pointer";

const INSTALLERS: { name: string; label: string; installed: (s: SetupStatus) => boolean; needsOllama?: boolean }[] = [
  { name: "kokoro_model", label: "Kokoro TTS voice (recommended)", installed: (s) => s.voice.kokoro },
  { name: "wakeword_model", label: "“Hey Jarvis” wake word", installed: (s) => s.voice.wakeword },
  { name: "piper_voice", label: "Piper TTS voice (fallback)", installed: (s) => s.voice.piper },
  { name: "ollama_model", label: "Ollama chat model", installed: (s) => s.ollama.chat_model_pulled, needsOllama: true },
  { name: "ollama_vision_model", label: "Ollama vision model", installed: (s) => s.ollama.vision_model_pulled, needsOllama: true },
  { name: "playwright_chromium", label: "Playwright Chromium (browser automation)", installed: (s) => s.playwright.chromium },
];

export default function SetupWizard() {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [config, setConfig] = useState<Record<string, SetupField> | null>(null);
  const [jobs, setJobs] = useState<Record<string, InstallJob>>({});
  const [step, setStep] = useState(0);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [tests, setTests] = useState<Record<string, TestResult | "running">>({});
  const [audioDevices, setAudioDevices] = useState<AudioDevice[]>([]);
  // Brain is the one skippable step Jarvis can't function without — warn once
  // before letting the skip through.
  const [brainSkipWarned, setBrainSkipWarned] = useState(false);

  useEffect(() => {
    const t = localStorage.getItem("token");
    if (!t) {
      router.replace("/login");
      return;
    }
    setToken(t);
  }, [router]);

  useEffect(() => {
    if (!token) return;
    getSetupStatus(token).then(setStatus).catch(() => {});
    getSetupConfig(token).then(setConfig).catch(() => {});
    getInstallStatus(token).then((j) => setJobs((prev) => ({ ...j, ...prev }))).catch(() => {});
  }, [token]);

  // Voice step: load audio devices when the user reaches it.
  useEffect(() => {
    if (!token || step !== 6 || audioDevices.length > 0) return;
    listAudioDevices(token).then(setAudioDevices).catch(() => {});
  }, [token, step, audioDevices.length]);

  const anyRunning = Object.values(jobs).some((j) => j.status === "running");
  useEffect(() => {
    if (!token || !anyRunning) return;
    const timer = setInterval(async () => {
      try {
        const j = await getInstallStatus(token);
        setJobs(j);
        if (!Object.values(j).some((x) => x.status === "running")) {
          setStatus(await getSetupStatus(token));
          setConfig(await getSetupConfig(token)); // pairing writes telegram_chat_id
        }
      } catch {
        // transient — next tick retries
      }
    }, 2000);
    return () => clearInterval(timer);
  }, [token, anyRunning]);

  function skipBrain() {
    const configured = status
      ? status.llm.provider === "ollama"
        ? status.ollama.reachable && status.ollama.chat_model_pulled
        : status.llm.credentials
      : false;
    if (!configured && !brainSkipWarned) {
      setBrainSkipWarned(true);
      setNote(
        "Without a brain, Jarvis can't answer anything. You can add one later in Settings → AI — or press skip again to continue."
      );
      return;
    }
    next();
  }

  function next() {
    setNote("");
    if (step >= STEPS.length - 1) {
      // ?welcome=1 → the chat page auto-sends an intro message, so the first
      // thing a brand-new user sees after setup is Jarvis actually working.
      router.replace("/?welcome=1");
    } else {
      setStep(step + 1);
    }
  }

  function field(name: string, label: string, kind: "text" | "password" = "text") {
    const cfg = config?.[name];
    const current = name in values ? values[name] : cfg?.secret ? "" : String(cfg?.value ?? "");
    return (
      <label className="block space-y-1">
        <span className="text-[10px] text-cyan-700 uppercase tracking-wider">{label}</span>
        <input
          type={kind}
          value={current}
          placeholder={cfg?.secret ? String(cfg.value || "not set") : undefined}
          onChange={(e) => setValues((prev) => ({ ...prev, [name]: e.target.value }))}
          className={INPUT_CLASS}
        />
      </label>
    );
  }

  function keyHelp(providerName: string) {
    const h = PROVIDER_KEY_HELP[providerName];
    if (!h) return null;
    return (
      <p className="text-[10px] text-cyan-700">
        Get a key at{" "}
        <a
          href={h.url}
          target="_blank"
          rel="noreferrer"
          className="text-cyan-400 hover:text-cyan-200 underline"
        >
          {h.label}
        </a>
      </p>
    );
  }

  async function recheckStatus() {
    if (token) setStatus(await getSetupStatus(token));
  }

  async function saveFields(names: string[]): Promise<boolean> {
    if (!token) return false;
    const edited: Record<string, unknown> = {};
    for (const n of names) if (n in values) edited[n] = values[n];
    if (Object.keys(edited).length === 0) return true;
    try {
      await putSetupConfig(edited, token);
      const [c, s] = await Promise.all([getSetupConfig(token), getSetupStatus(token)]);
      setConfig(c);
      setStatus(s);
      return true;
    } catch (e) {
      setNote(e instanceof Error ? e.message : "Save failed");
      return false;
    }
  }

  async function saveAndContinue(names: string[]) {
    setBusy(true);
    setNote("");
    if (await saveFields(names)) next();
    setBusy(false);
  }

  // Test buttons everywhere: save the section's typed values first, then make
  // one cheap real call and show pass/fail with the actual error.
  async function handleTest(name: string, fieldsToSave: string[]) {
    if (!token) return;
    setNote("");
    setTests((prev) => ({ ...prev, [name]: "running" }));
    if (!(await saveFields(fieldsToSave))) {
      setTests((prev) => ({ ...prev, [name]: { ok: false, detail: "Save failed" } }));
      return;
    }
    try {
      const result = await testIntegration(name, token);
      setTests((prev) => ({ ...prev, [name]: result }));
    } catch (e) {
      setTests((prev) => ({
        ...prev,
        [name]: { ok: false, detail: e instanceof Error ? e.message : "Test failed" },
      }));
    }
  }

  function testBadge(name: string) {
    const t = tests[name];
    if (!t) return null;
    if (t === "running") return <p className="text-xs text-cyan-300">Testing…</p>;
    return (
      <p className={`text-xs ${t.ok ? "text-cyan-300" : "text-red-300"}`}>
        {t.ok ? "✓ " : "✗ "}
        {t.detail}
      </p>
    );
  }

  async function handleSecure() {
    if (!token) return;
    setNote("");
    if (newPassword.length < 8) {
      setNote("Password must be at least 8 characters.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setNote("Passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      await secureCredentials(newPassword, token);
      const username = localStorage.getItem("username");
      if (!username) {
        localStorage.removeItem("token");
        router.replace("/login");
        return;
      }
      const fresh = await login(username, newPassword);
      localStorage.setItem("token", fresh);
      setToken(fresh);
      next();
    } catch {
      setNote("Failed to update credentials.");
    } finally {
      setBusy(false);
    }
  }

  async function handleInstall(name: string) {
    if (!token) return;
    try {
      await startInstall(name, token);
      setJobs((prev) => ({ ...prev, [name]: { status: "running", progress: null, detail: "" } }));
    } catch {
      setNote(`Failed to start ${name}`);
    }
  }

  async function handleSpotifyConnect() {
    if (!token) return;
    setNote("");
    try {
      if (!(await saveFields(["spotify_client_id", "spotify_client_secret"]))) return;
      await connectSpotify(token);
      setJobs((prev) => ({
        ...prev,
        spotify_oauth: { status: "running", progress: null, detail: "" },
      }));
    } catch (e) {
      setNote(e instanceof Error ? e.message : "Failed to start Spotify connect");
    }
  }

  async function handlePairTelegram() {
    if (!token) return;
    setNote("");
    try {
      if (!(await saveFields(["telegram_bot_token"]))) return;
      await pairTelegram(token);
      setJobs((prev) => ({
        ...prev,
        telegram_pair: { status: "running", progress: null, detail: "Starting…" },
      }));
    } catch (e) {
      setNote(e instanceof Error ? e.message : "Failed to start pairing");
    }
  }

  async function handleSpeakerTest() {
    if (!token) return;
    setNote("");
    try {
      const blob = await synthesizeSpeech("Hello. I am Jarvis, and your speakers are working.", token);
      await new Audio(URL.createObjectURL(blob)).play();
    } catch (e) {
      setNote(e instanceof Error ? e.message : "Speaker test failed");
    }
  }

  function deviceSelect(name: string, label: string, kind: "inputs" | "outputs") {
    const cfg = config?.[name];
    const current = name in values ? values[name] : String(cfg?.value ?? "");
    return (
      <label className="block space-y-1">
        <span className="text-[10px] text-cyan-700 uppercase tracking-wider">{label}</span>
        <select
          value={current}
          onChange={(e) => setValues((prev) => ({ ...prev, [name]: e.target.value }))}
          className={INPUT_CLASS}
        >
          <option value="" className="bg-slate-900">System default</option>
          {audioDevices
            .filter((d) => d[kind] > 0)
            .map((d) => (
              <option key={d.index} value={String(d.index)} className="bg-slate-900">
                {d.index}: {d.name}
              </option>
            ))}
        </select>
      </label>
    );
  }

  if (!token) return null;

  const provider = values.llm_provider ?? String(config?.llm_provider?.value ?? "claude");
  const claudeModel = values.anthropic_model ?? String(config?.anthropic_model?.value ?? CLAUDE_MODELS[0]);
  const spotifyJob = jobs.spotify_oauth;
  const pairJob = jobs.telegram_pair;
  const voiceCheckJob = jobs.voice_check;
  const forcedSecurity = Boolean(status?.needs_onboarding);

  return (
    <main className="min-h-screen flex items-center justify-center font-hudmono text-gray-100">
      <div className="w-full max-w-xl px-4 py-8 space-y-4">
        <div className="text-center boot-in">
          <h1 className="font-orbitron holo-chroma text-2xl tracking-widest text-cyan-400">JARVIS</h1>
          <p className="text-cyan-700 text-xs mt-1 tracking-[0.3em] uppercase">first-run setup</p>
        </div>

        {/* Stepper */}
        <div className="flex items-center justify-center gap-2">
          {STEPS.map((label, i) => (
            <div key={label} className="flex items-center gap-2">
              <span
                className={`h-2 w-2 rounded-full ${
                  i < step ? "bg-cyan-400" : i === step ? "bg-cyan-300 voice-dot-awake" : "bg-gray-700"
                }`}
                title={label}
              />
            </div>
          ))}
        </div>
        <p className="text-center text-[10px] text-cyan-600 uppercase tracking-[0.25em]">
          Step {step + 1} of {STEPS.length} — {STEPS[step]}
        </p>

        <div className="holo-panel holo-brackets p-5 space-y-4 boot-in">
          {note && <p className="text-xs text-amber-300 glow-text-amber">{note}</p>}

          {step === 0 && (
            <>
              <p className="text-xs text-cyan-200/80 leading-relaxed">
                Set a real password. This also generates a fresh JWT signing secret,
                replacing the insecure defaults.
                {forcedSecurity && " This step is required before anything else."}
              </p>
              {status && !status.needs_onboarding && (
                <p className="text-xs text-cyan-400">Credentials are already secured — you can skip this step.</p>
              )}
              <input
                type="password"
                placeholder="New password (min 8 chars)"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                className={INPUT_CLASS}
              />
              <input
                type="password"
                placeholder="Confirm new password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                className={INPUT_CLASS}
              />
              <div className="flex items-center justify-between">
                <button onClick={handleSecure} disabled={busy || !newPassword} className={BUTTON_CLASS}>
                  {busy ? "Securing..." : "Secure & continue"}
                </button>
                {!forcedSecurity && (
                  <button onClick={next} className={SKIP_CLASS}>skip</button>
                )}
              </div>
            </>
          )}

          {step === 1 && (
            <>
              <p className="text-xs text-cyan-200/80 leading-relaxed">
                Jarvis needs a “brain” — the AI it thinks with. Two ways to go:
              </p>
              <ul className="text-xs text-cyan-200/70 leading-relaxed space-y-1 list-none pl-0">
                <li>
                  <span className="text-cyan-400">Easiest —</span> a cloud brain (Claude, OpenAI, or
                  Gemini): paste an API key and it works instantly. Costs a small amount per use.
                </li>
                <li>
                  <span className="text-cyan-400">Private &amp; free —</span> Ollama runs entirely on
                  this computer: no key, no per-use cost, but it needs a fairly powerful PC and a
                  large one-time download.
                </li>
              </ul>
              <p className="text-[10px] text-cyan-700">
                Not sure? Pick Claude — it’s the simplest to get working. “Save &amp; test brain”
                proves it works before you continue.
              </p>
              <label className="block space-y-1">
                <span className="text-[10px] text-cyan-700 uppercase tracking-wider">Provider</span>
                <select
                  value={provider}
                  onChange={(e) => setValues((prev) => ({ ...prev, llm_provider: e.target.value }))}
                  className={INPUT_CLASS}
                >
                  {["claude", "openai", "gemini", "ollama"].map((o) => (
                    <option key={o} value={o} className="bg-slate-900">{PROVIDER_LABEL[o] ?? o}</option>
                  ))}
                </select>
              </label>
              {provider === "claude" && (
                <>
                  {field("anthropic_api_key", "Anthropic API key", "password")}
                  {keyHelp("claude")}
                  <label className="block space-y-1">
                    <span className="text-[10px] text-cyan-700 uppercase tracking-wider">Claude model</span>
                    <select
                      value={claudeModel}
                      onChange={(e) => setValues((prev) => ({ ...prev, anthropic_model: e.target.value }))}
                      className={INPUT_CLASS}
                    >
                      {CLAUDE_MODELS.map((m) => (
                        <option key={m} value={m} className="bg-slate-900">{m}</option>
                      ))}
                    </select>
                  </label>
                </>
              )}
              {provider === "openai" && (
                <>
                  {field("openai_api_key", "OpenAI API key", "password")}
                  {keyHelp("openai")}
                </>
              )}
              {provider === "gemini" && (
                <>
                  {field("google_api_key", "Google API key", "password")}
                  {keyHelp("gemini")}
                </>
              )}
              {provider === "ollama" && (
                <>
                  {field("ollama_base_url", "Ollama base URL")}
                  {field("ollama_model", "Chat model")}
                  {status?.ollama.reachable ? (
                    // Runtime is up — offer the one-click model pull right here
                    // instead of sending the user to the last step.
                    (() => {
                      const job = jobs.ollama_model;
                      const model = values.ollama_model ?? String(config?.ollama_model?.value ?? "");
                      if (status.ollama.chat_model_pulled && job?.status !== "running") {
                        return <p className="text-xs text-cyan-400">✓ Ollama is running and {model} is downloaded.</p>;
                      }
                      if (job?.status === "running") {
                        return (
                          <div className="space-y-1">
                            <p className="text-xs text-cyan-300">
                              Downloading {model}… {job.progress != null ? `${job.progress}%` : ""}
                            </p>
                            {job.progress != null && (
                              <div className="h-1.5 w-full rounded-sm bg-cyan-950/60">
                                <div className="h-full rounded-sm bg-cyan-400/80" style={{ width: `${job.progress}%` }} />
                              </div>
                            )}
                          </div>
                        );
                      }
                      return (
                        <div className="space-y-1.5">
                          <p className="text-xs text-cyan-400">✓ Ollama is running.</p>
                          <button onClick={() => handleInstall("ollama_model")} className={BUTTON_CLASS}>
                            {job?.status === "error" ? "Retry download" : `Download ${model} (several GB)`}
                          </button>
                          {job?.status === "error" && <p className="text-[10px] text-red-300">{job.detail}</p>}
                        </div>
                      );
                    })()
                  ) : (
                    // Runtime missing — install it in-place (winget) or link out.
                    <div className="space-y-2">
                      <p className="text-xs text-amber-300">
                        Ollama isn&apos;t running yet. Install it below, or download it from{" "}
                        <a href="https://ollama.com/download" target="_blank" rel="noreferrer" className="text-cyan-400 hover:text-cyan-200 underline">
                          ollama.com/download
                        </a>
                        .
                      </p>
                      {jobs.ollama_runtime?.status === "running" ? (
                        <p className="text-xs text-cyan-300">Installing Ollama… {jobs.ollama_runtime.detail || "working…"}</p>
                      ) : (
                        <div className="flex items-center gap-3">
                          <button onClick={() => handleInstall("ollama_runtime")} className={BUTTON_CLASS}>
                            {jobs.ollama_runtime?.status === "error" ? "Retry install" : "Install Ollama"}
                          </button>
                          <button onClick={recheckStatus} className={SKIP_CLASS}>recheck</button>
                        </div>
                      )}
                      {jobs.ollama_runtime?.status === "error" && (
                        <p className="text-[10px] text-red-300">{jobs.ollama_runtime.detail}</p>
                      )}
                    </div>
                  )}
                </>
              )}
              {testBadge("llm")}
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <button
                    onClick={() =>
                      handleTest("llm", [
                        "llm_provider", "anthropic_api_key", "anthropic_model",
                        "openai_api_key", "google_api_key", "ollama_base_url", "ollama_model",
                      ])
                    }
                    disabled={tests.llm === "running"}
                    className={BUTTON_CLASS}
                  >
                    {tests.llm === "running" ? "Testing..." : "Save & test brain"}
                  </button>
                  <button
                    onClick={() =>
                      saveAndContinue([
                        "llm_provider", "anthropic_api_key", "anthropic_model",
                        "openai_api_key", "google_api_key", "ollama_base_url", "ollama_model",
                      ])
                    }
                    disabled={busy}
                    className={BUTTON_CLASS}
                  >
                    {busy ? "Saving..." : "Continue"}
                  </button>
                </div>
                <button onClick={skipBrain} className={SKIP_CLASS}>skip</button>
              </div>
            </>
          )}

          {step === 2 && (
            <>
              <p className="text-xs text-cyan-200/80 leading-relaxed">
                Gmail access uses an app password (not your account password) — create
                one at myaccount.google.com → Security → App passwords.
              </p>
              {field("gmail_email", "Gmail address")}
              {field("gmail_app_password", "Gmail app password", "password")}
              {testBadge("email")}
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <button
                    onClick={() => handleTest("email", ["gmail_email", "gmail_app_password"])}
                    disabled={tests.email === "running"}
                    className={BUTTON_CLASS}
                  >
                    {tests.email === "running" ? "Testing..." : "Test"}
                  </button>
                  <button
                    onClick={() => saveAndContinue(["gmail_email", "gmail_app_password"])}
                    disabled={busy}
                    className={BUTTON_CLASS}
                  >
                    {busy ? "Saving..." : "Save & continue"}
                  </button>
                </div>
                <button onClick={next} className={SKIP_CLASS}>skip</button>
              </div>
            </>
          )}

          {step === 3 && (
            <>
              <p className="text-xs text-cyan-200/80 leading-relaxed">
                A GitHub personal access token lets Jarvis list PRs and issues and
                create issues — github.com → Settings → Developer settings → Tokens.
              </p>
              {field("github_token", "Personal access token", "password")}
              {field("github_default_repo", "Default repo (owner/name)")}
              {testBadge("github")}
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <button
                    onClick={() => handleTest("github", ["github_token", "github_default_repo"])}
                    disabled={tests.github === "running"}
                    className={BUTTON_CLASS}
                  >
                    {tests.github === "running" ? "Testing..." : "Test"}
                  </button>
                  <button
                    onClick={() => saveAndContinue(["github_token", "github_default_repo"])}
                    disabled={busy}
                    className={BUTTON_CLASS}
                  >
                    {busy ? "Saving..." : "Save & continue"}
                  </button>
                </div>
                <button onClick={next} className={SKIP_CLASS}>skip</button>
              </div>
            </>
          )}

          {step === 4 && (
            <>
              <p className="text-xs text-cyan-200/80 leading-relaxed">
                Create a free app at developer.spotify.com/dashboard with redirect URI
                http://127.0.0.1:8888/callback, paste its credentials, then Connect —
                a browser window will open to authorize.
              </p>
              {field("spotify_client_id", "Client ID")}
              {field("spotify_client_secret", "Client secret", "password")}
              {testBadge("spotify")}
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <button
                    onClick={handleSpotifyConnect}
                    disabled={busy || spotifyJob?.status === "running"}
                    className={BUTTON_CLASS}
                  >
                    {spotifyJob?.status === "running" ? "Waiting for browser..." : "Connect Spotify"}
                  </button>
                  {(spotifyJob?.status === "done" || status?.spotify.connected) && (
                    <button
                      onClick={() => handleTest("spotify", [])}
                      disabled={tests.spotify === "running"}
                      className={BUTTON_CLASS}
                    >
                      {tests.spotify === "running" ? "Testing..." : "Test"}
                    </button>
                  )}
                  {spotifyJob?.status === "error" && (
                    <span className="text-xs text-red-300">{spotifyJob.detail}</span>
                  )}
                </div>
                <button onClick={next} className={SKIP_CLASS}>
                  {spotifyJob?.status === "done" || status?.spotify.connected ? "continue" : "skip"}
                </button>
              </div>
            </>
          )}

          {step === 5 && (
            <>
              <p className="text-xs text-cyan-200/80 leading-relaxed">
                Message Jarvis from your phone. Create a bot with @BotFather on
                Telegram, paste its token, then Pair — send your bot any message and
                Jarvis locks onto your chat automatically.
              </p>
              {field("telegram_bot_token", "Bot token", "password")}
              {status?.telegram.paired && (
                <p className="text-xs text-cyan-400">✓ Paired — chat id is saved.</p>
              )}
              {pairJob?.status === "running" && (
                <p className="text-xs text-cyan-300">{pairJob.detail || "Waiting…"}</p>
              )}
              {pairJob?.status === "done" && (
                <p className="text-xs text-cyan-300">✓ {pairJob.detail}</p>
              )}
              {pairJob?.status === "error" && (
                <p className="text-xs text-red-300">{pairJob.detail}</p>
              )}
              {testBadge("telegram")}
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <button
                    onClick={handlePairTelegram}
                    disabled={pairJob?.status === "running"}
                    className={BUTTON_CLASS}
                  >
                    {pairJob?.status === "running" ? "Waiting for message..." : "Save & pair"}
                  </button>
                  <button
                    onClick={() => handleTest("telegram", ["telegram_bot_token"])}
                    disabled={tests.telegram === "running"}
                    className={BUTTON_CLASS}
                  >
                    {tests.telegram === "running" ? "Testing..." : "Test"}
                  </button>
                </div>
                <button onClick={next} className={SKIP_CLASS}>skip</button>
              </div>
              <p className="text-[10px] text-cyan-800">
                Note: if the Telegram bridge is already running with this token, pairing
                can conflict with it — after pairing, quit Jarvis from its tray icon and
                open it again.
              </p>
            </>
          )}

          {step === 6 && (
            <>
              <p className="text-xs text-cyan-200/80 leading-relaxed">
                Pick audio devices and check them — everything runs on this machine.
                The mic check listens for 4 seconds and reports level + wake-word
                score, so say “hey jarvis” while it runs.
              </p>
              {deviceSelect("audio_input_device", "Microphone", "inputs")}
              {deviceSelect("audio_output_device", "Speakers", "outputs")}
              <div className="flex items-center gap-3">
                <button
                  onClick={() => saveFields(["audio_input_device", "audio_output_device"])}
                  className={BUTTON_CLASS}
                >
                  Save devices
                </button>
                <button onClick={handleSpeakerTest} className={BUTTON_CLASS}>
                  Test speakers
                </button>
                <button
                  onClick={() => handleInstall("voice_check")}
                  disabled={voiceCheckJob?.status === "running"}
                  className={BUTTON_CLASS}
                >
                  {voiceCheckJob?.status === "running" ? "Listening..." : "Mic + wake word check"}
                </button>
              </div>
              {voiceCheckJob && voiceCheckJob.status !== "running" && (
                <p className={`text-xs ${voiceCheckJob.status === "done" ? "text-cyan-300" : "text-red-300"}`}>
                  {voiceCheckJob.detail}
                </p>
              )}
              {voiceCheckJob?.status === "running" && (
                <p className="text-xs text-cyan-300">{voiceCheckJob.detail || "Listening…"}</p>
              )}
              <div className="space-y-2">
                {INSTALLERS.map((inst) => {
                  const job = jobs[inst.name];
                  const installed = status ? inst.installed(status) : false;
                  const running = job?.status === "running";
                  const blocked = inst.needsOllama && status ? !status.ollama.reachable : false;
                  return (
                    <div key={inst.name} className="border border-cyan-900/40 rounded-sm px-3 py-2.5 space-y-1.5">
                      <div className="flex items-center justify-between gap-3">
                        <span className="text-xs text-cyan-100">{inst.label}</span>
                        {installed && !running ? (
                          <span className="text-[10px] text-cyan-400 uppercase tracking-wider">✓ installed</span>
                        ) : running ? (
                          <span className="text-[10px] text-cyan-300 uppercase tracking-wider">
                            {job.progress != null ? `${job.progress}%` : "working..."}
                          </span>
                        ) : (
                          <button
                            onClick={() => handleInstall(inst.name)}
                            disabled={blocked}
                            title={blocked ? "Ollama is not reachable" : undefined}
                            className={BUTTON_CLASS}
                          >
                            {job?.status === "error" ? "Retry" : "Install"}
                          </button>
                        )}
                      </div>
                      {running &&
                        (job.progress != null ? (
                          <div className="h-1.5 w-full rounded-sm bg-cyan-950/60">
                            <div
                              className="h-full rounded-sm bg-cyan-400/80 shadow-[0_0_8px_rgba(56,189,248,0.5)] transition-all"
                              style={{ width: `${job.progress}%` }}
                            />
                          </div>
                        ) : (
                          <div className="hud-loader h-1.5 w-full rounded-sm" />
                        ))}
                      {job?.status === "error" && (
                        <p className="text-[10px] text-red-300 truncate">{job.detail}</p>
                      )}
                    </div>
                  );
                })}
              </div>
              <div className="flex items-center justify-end">
                <button onClick={next} className={BUTTON_CLASS}>Finish</button>
              </div>
            </>
          )}
        </div>

        <p className="text-center text-[10px] text-cyan-800 uppercase tracking-wider">
          Everything here can be changed later in Settings.
        </p>
      </div>
    </main>
  );
}
