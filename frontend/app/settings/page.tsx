"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import Sidebar from "@/app/components/Sidebar";
import ActivityCenter from "@/app/components/ActivityCenter";
import ScheduledCenter from "@/app/components/ScheduledCenter";
import HelpModal from "@/app/components/HelpModal";
import { useShellSurfaces } from "@/app/components/useShellSurfaces";
import { useToast } from "@/app/components/ToastProvider";
import {
  connectSpotify,
  createDevice,
  createPhrase,
  createWebhook,
  deleteContact,
  deleteFact,
  deleteNote,
  deletePhrase,
  deleteSchedule,
  deleteWebhook,
  disable2FA,
  enable2FA,
  generate2FA,
  getAuditLog,
  getContact,
  getHealth,
  getLlmMetrics,
  getPerformanceMetrics,
  exportPersonalSetup,
  importPersonalSetup,
  createScene,
  deleteScene,
  listScenes,
  runScene,
  listRoutines,
  runRoutine,
  updateRoutine,
  getMemoryDashboard,
  pinMemoryFact,
  getInstallStatus,
  getMemoryOverview,
  getNote,
  getSetupConfig,
  getDiagnostics,
  getSetupStatus,
  listDevices,
  listPhrases,
  listSchedules,
  listWebhooks,
  login,
  putContact,
  putFact,
  putNote,
  putSetupConfig,
  putSummary,
  revokeDevice,
  testIntegration,
  updateSchedule,
  updateWebhook,
  secureCredentials,
  startInstall,
  type AuditEntry,
  type CustomPhrase,
  type RoomScene,
  type SceneAction,
  type Routine,
  type MemoryDashboard,
  type MemoryContact,
  type MemoryOverview,
  type HealthInfo,
  type LlmMetrics,
  type PerformanceMetrics,
  type InstallJob,
  type SatelliteDevice,
  type ScheduledTask,
  type Webhook,
  type SetupField,
  type SetupStatus,
  type TestResult,
  type TwoFAGenerate,
} from "@/lib/api";

type FieldDef = {
  name: string;
  label: string;
  kind: "text" | "password" | "select" | "checkbox";
  options?: string[];
  providers?: string[]; // only render when llm_provider is one of these (e.g. no "Claude model" under ollama)
};

type SectionDef = { title: string; fields: FieldDef[]; spotify?: boolean };

// Milestone AC — setup health panel: every integration as configured/untested/
// failing, reusing the /setup/test endpoints so post-onboarding drift is visible.
const HEALTH_ROWS: { name: string; label: string; configured: (s: SetupStatus) => boolean }[] = [
  { name: "llm", label: "LLM brain", configured: (s) => s.llm.credentials },
  { name: "email", label: "Gmail", configured: (s) => s.email.configured },
  { name: "github", label: "GitHub", configured: (s) => s.github.configured },
  { name: "spotify", label: "Spotify", configured: (s) => s.spotify.connected },
  { name: "discord", label: "Discord", configured: (s) => s.discord.configured },
  { name: "telegram", label: "Telegram", configured: (s) => s.telegram.configured },
  { name: "homeassistant", label: "Home Assistant", configured: (s) => s.homeassistant.configured },
  { name: "code_sandbox", label: "Code sandbox (Docker)", configured: (s) => s.code_sandbox.enabled },
];

const SECTIONS: SectionDef[] = [
  {
    title: "LLM",
    fields: [
      { name: "llm_provider", label: "Provider", kind: "select", options: ["claude", "openai", "gemini", "nvidia", "groq", "ollama"] },
      { name: "anthropic_api_key", label: "Anthropic API key", kind: "password", providers: ["claude"] },
      {
        name: "anthropic_model",
        label: "Claude model",
        kind: "select",
        options: ["claude-sonnet-4-6", "claude-sonnet-5", "claude-opus-4-8", "claude-haiku-4-5"],
        providers: ["claude"],
      },
      { name: "openai_api_key", label: "OpenAI API key", kind: "password", providers: ["openai"] },
      { name: "google_api_key", label: "Google API key", kind: "password", providers: ["gemini"] },
      { name: "nvidia_api_key", label: "NVIDIA NIM API key", kind: "password", providers: ["nvidia"] },
      { name: "nvidia_model", label: "NVIDIA NIM model", kind: "text", providers: ["nvidia"] },
      { name: "groq_api_key", label: "Groq API key", kind: "password", providers: ["groq"] },
      { name: "groq_model", label: "Groq model", kind: "text", providers: ["groq"] },
      { name: "ollama_base_url", label: "Ollama base URL", kind: "text", providers: ["ollama"] },
      { name: "ollama_model", label: "Ollama chat model", kind: "text", providers: ["ollama"] },
      { name: "ollama_vision_model", label: "Ollama vision model", kind: "text", providers: ["ollama"] },
    ],
  },
  {
    title: "Email",
    fields: [
      { name: "gmail_email", label: "Gmail address", kind: "text" },
      { name: "gmail_app_password", label: "Gmail app password", kind: "password" },
    ],
  },
  {
    title: "GitHub",
    fields: [
      { name: "github_token", label: "Personal access token", kind: "password" },
      { name: "github_default_repo", label: "Default repo (owner/name)", kind: "text" },
    ],
  },
  {
    title: "Discord",
    fields: [
      { name: "discord_bot_token", label: "Bot token", kind: "password" },
      { name: "discord_default_channel_id", label: "Default channel ID", kind: "text" },
    ],
  },
  {
    title: "Spotify",
    spotify: true,
    fields: [
      { name: "spotify_client_id", label: "Client ID", kind: "text" },
      { name: "spotify_client_secret", label: "Client secret", kind: "password" },
    ],
  },
  {
    title: "Home Assistant",
    fields: [
      { name: "homeassistant_url", label: "Base URL (e.g. http://homeassistant.local:8123)", kind: "text" },
      { name: "homeassistant_token", label: "Long-lived access token", kind: "password" },
    ],
  },
  {
    title: "Weather",
    fields: [{ name: "default_location", label: "Default location", kind: "text" }],
  },
  {
    title: "Calendar",
    fields: [
      { name: "calendar_password", label: "CalDAV password", kind: "password" },
      { name: "calendar_port", label: "Radicale port", kind: "text" },
    ],
  },
  {
    title: "Briefings",
    fields: [
      { name: "briefing_enabled", label: "Daily briefing enabled", kind: "checkbox" },
      { name: "briefing_time", label: "Briefing time (HH:MM)", kind: "text" },
    ],
  },
  {
    title: "Sleep-time memory",
    fields: [
      {
        name: "sleep_memory_enabled",
        label: "Idle memory consolidation (fact dedupe, summary rewrite, fact extraction)",
        kind: "checkbox",
      },
      { name: "sleep_memory_idle_minutes", label: "Idle minutes before a pass", kind: "text" },
    ],
  },
  {
    title: "Heartbeat",
    fields: [
      {
        name: "heartbeat_enabled",
        label: 'Periodic checks of the note titled "heartbeat checklist" — alerts only when something needs attention',
        kind: "checkbox",
      },
      { name: "heartbeat_interval_minutes", label: "Minutes between checks", kind: "text" },
    ],
  },
  {
    title: "Announcements",
    fields: [
      {
        name: "announce_enabled",
        label:
          "Speak reminders, briefings, task results and timer chimes on speaker devices (applies to newly connected devices)",
        kind: "checkbox",
      },
    ],
  },
  {
    title: "Semantic memory",
    fields: [
      {
        name: "semantic_memory_enabled",
        label: "Recall notes, facts and read documents by meaning (needs the embedding model pulled; restart to backfill existing ones)",
        kind: "checkbox",
      },
      { name: "embedding_model", label: "Embedding model (Ollama, e.g. nomic-embed-text)", kind: "text" },
    ],
  },
  {
    title: "Backups",
    fields: [
      { name: "backup_enabled", label: "Scheduled DB backups (on startup + daily)", kind: "checkbox" },
      { name: "backup_dir", label: "Backup folder (blank = backend/backups; use a synced folder for offsite)", kind: "text" },
    ],
  },
  {
    title: "Native voice",
    fields: [
      { name: "local_voice_enabled", label: "Always-on local voice (PC mic/speaker)", kind: "checkbox" },
      { name: "local_voice_muted", label: "Mute the always-on microphone (applies immediately)", kind: "checkbox" },
      { name: "tts_voice", label: "Text-to-speech voice", kind: "select", options: ["kokoro", "piper", "custom_piper"] },
      { name: "custom_piper_model", label: "Custom Piper model filename (.onnx, stored in voice_models)", kind: "text" },
      { name: "audio_input_device", label: "Audio input device (index or name, blank = default)", kind: "text" },
      { name: "audio_output_device", label: "Audio output device (index or name, blank = default)", kind: "text" },
      { name: "wakeword_model", label: "Wake word (Jarvis requires a trained personal verifier)", kind: "select", options: ["hey_jarvis", "jarvis"] },
      { name: "bargein_enabled", label: "Barge-in (say 'hey jarvis' to interrupt a reply)", kind: "checkbox" },
      { name: "bargein_threshold", label: "Barge-in wake threshold (above the wake word threshold)", kind: "text" },
      { name: "bare_stop_enabled", label: "Say 'stop' or 'cancel' to stop a spoken reply", kind: "checkbox" },
    ],
  },
  {
    title: "Advanced",
    fields: [
      {
        name: "terminal_enabled",
        label: "Interactive local terminal (restart required; disable to remove the PTY surface entirely)",
        kind: "checkbox",
      },
      {
        name: "code_sandbox",
        label: "run_code Python sandbox (docker = network-none container, no host access; PowerShell/shell always run on the host)",
        kind: "select",
        options: ["off", "docker"],
      },
      {
        name: "secrets_in_keyring",
        label: "Store secrets in the OS credential store (keeps API keys/tokens out of plaintext .env; restart to migrate existing ones)",
        kind: "checkbox",
      },
      { name: "file_search_root", label: "File search root", kind: "text" },
      { name: "image_gen_model", label: "Image generation model (Hugging Face id)", kind: "text" },
      { name: "task_timeout_seconds", label: "Autonomous task timeout (seconds)", kind: "text" },
      {
        name: "task_planning_enabled",
        label: "Give background tasks a plan/checklist tool (helps multi-step reliability; adds rounds)",
        kind: "checkbox",
      },
      { name: "wakeword_threshold", label: "Wake word threshold", kind: "text" },
      { name: "wakeword_verifier_threshold", label: "Jarvis verifier threshold", kind: "text" },
      { name: "silence_rms_threshold", label: "Silence RMS threshold", kind: "text" },
      { name: "silence_frames_to_stop", label: "Silence frames to stop", kind: "text" },
      { name: "voice_sentence_min_chars", label: "Minimum TTS sentence characters (lower = faster first audio)", kind: "text" },
      { name: "max_command_frames", label: "Max command frames", kind: "text" },
    ],
  },
];

const INSTALLERS: { name: string; label: string; installed: (s: SetupStatus) => boolean; needsOllama?: boolean }[] = [
  { name: "ollama_model", label: "Ollama chat model", installed: (s) => s.ollama.chat_model_pulled, needsOllama: true },
  { name: "ollama_vision_model", label: "Ollama vision model", installed: (s) => s.ollama.vision_model_pulled, needsOllama: true },
  { name: "kokoro_model", label: "Kokoro TTS voice", installed: (s) => s.voice.kokoro },
  { name: "piper_voice", label: "Piper TTS voice (fallback)", installed: (s) => s.voice.piper },
  { name: "wakeword_model", label: "“Hey Jarvis” wake word", installed: (s) => s.voice.wakeword },
  { name: "playwright_chromium", label: "Playwright Chromium", installed: (s) => s.playwright.chromium },
];

const SECTION_MAP: Record<string, SectionDef> = Object.fromEntries(SECTIONS.map((s) => [s.title, s]));

// Milestone AC UX pass — group the flat scroll into tabs. Sections are referenced
// by title; every SECTIONS entry lives in exactly one tab (see the switch below).
const TABS: { id: string; label: string; sections: string[] }[] = [
  { id: "ai", label: "AI", sections: ["LLM", "Semantic memory", "Sleep-time memory"] },
  { id: "memory", label: "Memory", sections: [] },
  {
    id: "integrations",
    label: "Integrations",
    sections: ["Email", "GitHub", "Discord", "Spotify", "Home Assistant", "Weather", "Calendar"],
  },
  { id: "voice", label: "Voice", sections: ["Native voice", "Announcements"] },
  { id: "automation", label: "Automation", sections: ["Briefings", "Heartbeat"] },
  { id: "security", label: "Security", sections: [] },
  { id: "system", label: "System", sections: ["Backups", "Advanced"] },
];

const TAB_IDS = new Set(TABS.map((tab) => tab.id));

function tabFromUrl(): string {
  if (typeof window === "undefined") return "ai";
  const requested = new URLSearchParams(window.location.search).get("tab");
  return requested && TAB_IDS.has(requested) ? requested : "ai";
}

function sectionId(title: string): string {
  return `settings-${title.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
}

const INPUT_CLASS =
  "field-calm w-full px-3 py-2 text-sm";

const BUTTON_CLASS =
  "button-primary px-4 py-2 text-xs font-medium cursor-pointer";

function Pill({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-lg border px-2 py-1 text-[10px] uppercase tracking-wider ${
        ok ? "border-zinc-600 text-zinc-300" : "border-zinc-700 text-zinc-500"
      }`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${ok ? "bg-accent" : "bg-zinc-600"}`} />
      {label}
    </span>
  );
}

export default function SettingsPage() {
  const { toast } = useToast();
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [config, setConfig] = useState<Record<string, SetupField> | null>(null);
  const [jobs, setJobs] = useState<Record<string, InstallJob>>({});
  const [edited, setEdited] = useState<Record<string, string | boolean>>({});
  const [activeTab, setActiveTab] = useState(tabFromUrl);
  const [settingsQuery, setSettingsQuery] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [restartFields, setRestartFields] = useState<string[]>([]);
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [securing, setSecuring] = useState(false);
  const [secureNote, setSecureNote] = useState("");
  const [devices, setDevices] = useState<SatelliteDevice[]>([]);
  const [newDeviceName, setNewDeviceName] = useState("");
  const [creatingDevice, setCreatingDevice] = useState(false);
  const [mintedToken, setMintedToken] = useState<{ id: string; name: string; token: string } | null>(null);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [llmMetrics, setLlmMetrics] = useState<LlmMetrics | null>(null);
  const [performanceMetrics, setPerformanceMetrics] = useState<PerformanceMetrics | null>(null);
  const [schedules, setSchedules] = useState<ScheduledTask[]>([]);
  const [webhooks, setWebhooks] = useState<Webhook[]>([]);
  const [newWebhookName, setNewWebhookName] = useState("");
  const [newWebhookTemplate, setNewWebhookTemplate] = useState("");
  const [creatingWebhook, setCreatingWebhook] = useState(false);
  const [mintedWebhook, setMintedWebhook] = useState<{ name: string; token: string; url: string } | null>(null);
  const [phrases, setPhrases] = useState<CustomPhrase[]>([]);
  const [scenes, setScenes] = useState<RoomScene[]>([]);
  const [routines, setRoutines] = useState<Routine[]>([]);
  const [memoryDashboard, setMemoryDashboard] = useState<MemoryDashboard | null>(null);
  const [sceneName, setSceneName] = useState("Gaming mode");
  const [sceneTrigger, setSceneTrigger] = useState("gaming mode");
  const [sceneLightTarget, setSceneLightTarget] = useState("");
  const [sceneLightAction, setSceneLightAction] = useState<"on" | "off">("on");
  const [sceneBrightness, setSceneBrightness] = useState("60");
  const [sceneColor, setSceneColor] = useState("0,120,255");
  const [sceneSpotify, setSceneSpotify] = useState("");
  const [sceneApp, setSceneApp] = useState("");
  const [sceneBusy, setSceneBusy] = useState(false);
  const [newPhrase, setNewPhrase] = useState("");
  const [newPhraseAction, setNewPhraseAction] = useState<"on" | "off" | "toggle" | "none">("on");
  const [newPhraseFilter, setNewPhraseFilter] = useState("");
  const [newPhraseSpotify, setNewPhraseSpotify] = useState("");
  const [newPhraseBrightness, setNewPhraseBrightness] = useState("");
  const [newPhraseColor, setNewPhraseColor] = useState("");
  const [creatingPhrase, setCreatingPhrase] = useState(false);
  const importRef = useRef<HTMLInputElement>(null);
  const [tests, setTests] = useState<Record<string, TestResult | "running">>({});
  const [twofaSetup, setTwofaSetup] = useState<TwoFAGenerate | null>(null);
  const [twofaCode, setTwofaCode] = useState("");
  const [twofaBusy, setTwofaBusy] = useState(false);
  const [twofaNote, setTwofaNote] = useState("");
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [copied, setCopied] = useState(false);
  // Milestone AV — memory viewer/editor. One row edits at a time: the fact
  // being edited, the note/contact expanded open. Summary edits buffer in a
  // draft that's null until touched (so a background refetch can't clobber
  // typing, and Save stays disabled while unchanged).
  const [memoryData, setMemoryData] = useState<MemoryOverview | null>(null);
  const [editingFactKey, setEditingFactKey] = useState<string | null>(null);
  const [factDraft, setFactDraft] = useState("");
  const [summaryDraft, setSummaryDraft] = useState<string | null>(null);
  const [openNote, setOpenNote] = useState<{ title: string; body: string } | null>(null);
  const [openContact, setOpenContact] = useState<MemoryContact | null>(null);
  const [memoryBusy, setMemoryBusy] = useState(false);
  // Milestone BD — Settings renders the real app shell instead of a
  // standalone page: the shared sidebar surfaces plus the help modal.
  // Milestone BE — deleting the remembered thread falls back to main on the
  // next visit to Chat.
  const shell = useShellSurfaces(token, (id) => {
    if (localStorage.getItem("session") === id) localStorage.removeItem("session");
  });
  const [helpOpen, setHelpOpen] = useState(false);
  // The active thread, for Recent highlighting. (Guarded: the static export
  // prerenders this component once at build time, without localStorage.)
  const [activeSessionId] = useState(() =>
    typeof window === "undefined" ? "main" : localStorage.getItem("session") ?? "main"
  );

  const allowNavigation = useRef(false);

  async function handleCopyDiagnostics() {
    if (!token) return;
    try {
      await navigator.clipboard.writeText(await getDiagnostics(token));
      setCopied(true);
      toast("Diagnostics copied", "success");
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setError("Couldn't copy diagnostics");
    }
  }

  async function copySecret(value: string, label: string) {
    try {
      await navigator.clipboard.writeText(value);
      toast(`${label} copied`, "success");
    } catch { setError(`Couldn't copy ${label.toLowerCase()}`); }
  }

  useEffect(() => { if (error) toast(error, "error"); }, [error, toast]);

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
    // Set each piece as it arrives — a slow /setup/status (integration probes)
    // must not delay the jobs snapshot, or a stale snapshot can land after an
    // Install click and clobber its "running" state.
    getSetupStatus(token).then(setStatus).catch(() => setError("Failed to load settings"));
    getSetupConfig(token).then(setConfig).catch(() => setError("Failed to load settings"));
    getInstallStatus(token).then((j) => setJobs((prev) => ({ ...j, ...prev }))).catch(() => {});
    listDevices(token).then(setDevices).catch(() => {});
    listSchedules(token).then(setSchedules).catch(() => {});
    listWebhooks(token).then(setWebhooks).catch(() => {});
    listPhrases(token).then(setPhrases).catch(() => {});
    listScenes(token).then(setScenes).catch(() => {});
    listRoutines(token).then(setRoutines).catch(() => {});
    getAuditLog(token).then(setAudit).catch(() => {});
    getLlmMetrics(token).then(setLlmMetrics).catch(() => {});
    getPerformanceMetrics(token).then(setPerformanceMetrics).catch(() => {});
    getHealth().then(setHealth).catch(() => {});
    getMemoryOverview(token).then(setMemoryData).catch(() => {});
    getMemoryDashboard(token).then(setMemoryDashboard).catch(() => {});
  }, [token]);

  // The native microphone loop can be unplugged or recover while Jarvis is
  // running, so refresh its status while its settings are on screen.
  useEffect(() => {
    if (!token || activeTab !== "voice") return;
    const refresh = () => getSetupStatus(token).then(setStatus).catch(() => {});
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => clearInterval(timer);
  }, [token, activeTab]);

  // BF: keep the category in the URL so links, refresh, and browser history
  // restore the same part of Settings.
  useEffect(() => {
    const syncTab = () => {
      if (window.location.pathname === "/settings") setActiveTab(tabFromUrl());
    };
    window.addEventListener("popstate", syncTab);
    return () => window.removeEventListener("popstate", syncTab);
  }, []);

  const pendingCount = Object.keys(edited).length;

  useEffect(() => {
    if (pendingCount === 0) return;
    const message = "You have unsaved settings. Leave without saving them?";
    const beforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = message;
    };
    const guardLink = (event: MouseEvent) => {
      if (allowNavigation.current || event.defaultPrevented || event.button !== 0) return;
      const link = (event.target as Element | null)?.closest("a[href]") as HTMLAnchorElement | null;
      if (!link || link.target === "_blank") return;
      const destination = new URL(link.href, window.location.href);
      if (destination.pathname === window.location.pathname && destination.search === window.location.search) return;
      if (!window.confirm(message)) {
        event.preventDefault();
        event.stopPropagation();
      } else {
        allowNavigation.current = true;
      }
    };
    // No popstate guard: the App Router consumes cross-page popstate before
    // page-level listeners run, so back-button leaves can't be intercepted.
    window.addEventListener("beforeunload", beforeUnload);
    document.addEventListener("click", guardLink, true);
    return () => {
      window.removeEventListener("beforeunload", beforeUnload);
      document.removeEventListener("click", guardLink, true);
    };
  }, [pendingCount]);

  function selectTab(id: string, targetSection?: string) {
    setActiveTab(id);
    const params = new URLSearchParams(window.location.search);
    params.set("tab", id);
    window.history.pushState(null, "", `/settings?${params.toString()}`);
    if (targetSection) {
      window.setTimeout(() => {
        document.getElementById(sectionId(targetSection))?.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 0);
    }
  }

  // Poll install jobs every 2s only while one is running.
  const anyRunning = Object.values(jobs).some((j) => j.status === "running");
  useEffect(() => {
    if (!token || !anyRunning) return;
    const timer = setInterval(async () => {
      try {
        const j = await getInstallStatus(token);
        setJobs(j);
        if (!Object.values(j).some((x) => x.status === "running")) {
          setStatus(await getSetupStatus(token));
        }
      } catch {
        // transient — next tick retries
      }
    }, 2000);
    return () => clearInterval(timer);
  }, [token, anyRunning]);

  function fieldValue(f: FieldDef): string | boolean {
    if (f.name in edited) return edited[f.name];
    const cfg = config?.[f.name];
    if (!cfg) return f.kind === "checkbox" ? false : "";
    if (f.kind === "checkbox") return Boolean(cfg.value);
    if (cfg.secret) return ""; // secrets render as placeholder mask only
    return String(cfg.value ?? "");
  }

  async function handleSaveAll() {
    if (!token) return;
    const values: Record<string, unknown> = { ...edited };
    if (Object.keys(values).length === 0) return;
    setSaving(true);
    setError("");
    try {
      const res = await putSetupConfig(values, token);
      setRestartFields((prev) => [...new Set([...prev, ...res.restart_required])]);
      setEdited({});
      const [c, s] = await Promise.all([getSetupConfig(token), getSetupStatus(token)]);
      setConfig(c);
      setStatus(s);
      toast("Settings saved", "success");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  async function handleSecure(e: React.FormEvent) {
    e.preventDefault();
    if (!token) return;
    setSecureNote("");
    if (newPassword.length < 8) {
      setSecureNote("Password must be at least 8 characters.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setSecureNote("Passwords do not match.");
      return;
    }
    setSecuring(true);
    try {
      await secureCredentials(newPassword, token);
      // Old tokens are dead (fresh JWT secret) — re-login silently.
      const username = localStorage.getItem("username");
      if (!username) {
        localStorage.removeItem("token");
        router.replace("/login");
        return;
      }
      const fresh = await login(username, newPassword);
      localStorage.setItem("token", fresh);
      setToken(fresh);
      setNewPassword("");
      setConfirmPassword("");
      setSecureNote("Credentials updated. A fresh JWT secret was generated.");
      setStatus(await getSetupStatus(fresh));
    } catch {
      setSecureNote("Failed to update credentials.");
    } finally {
      setSecuring(false);
    }
  }

  async function handleInstall(name: string) {
    if (!token) return;
    setError("");
    try {
      await startInstall(name, token);
      // Optimistic — the 2s poll takes over from here.
      setJobs((prev) => ({ ...prev, [name]: { status: "running", progress: null, detail: "" } }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to start install");
    }
  }

  async function handleSpotifyConnect() {
    if (!token) return;
    setError("");
    try {
      await connectSpotify(token);
      setJobs((prev) => ({
        ...prev,
        spotify_oauth: { status: "running", progress: null, detail: "" },
      }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to start Spotify connect");
    }
  }

  async function handleCreateDevice() {
    if (!token || !newDeviceName.trim()) return;
    setCreatingDevice(true);
    setError("");
    try {
      const created = await createDevice(newDeviceName.trim(), token);
      setMintedToken(created);
      setNewDeviceName("");
      setDevices(await listDevices(token));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to add satellite");
    } finally {
      setCreatingDevice(false);
    }
  }

  async function handleRevokeDevice(id: string) {
    if (!token) return;
    setError("");
    try {
      await revokeDevice(id, token);
      if (mintedToken?.id === id) setMintedToken(null);
      setDevices(await listDevices(token));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to revoke satellite");
    }
  }

  async function handleRunTest(name: string) {
    if (!token) return;
    setTests((prev) => ({ ...prev, [name]: "running" }));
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

  async function handleToggleSchedule(id: number, enabled: boolean) {
    if (!token) return;
    setError("");
    try {
      await updateSchedule(id, enabled, token);
      setSchedules(await listSchedules(token));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to update schedule");
    }
  }

  async function handleDeleteSchedule(id: number) {
    if (!token) return;
    setError("");
    try {
      await deleteSchedule(id, token);
      setSchedules(await listSchedules(token));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to delete schedule");
    }
  }

  async function handleCreateWebhook() {
    if (!token || !newWebhookName.trim() || !newWebhookTemplate.trim()) return;
    setCreatingWebhook(true);
    setError("");
    try {
      const created = await createWebhook(newWebhookName.trim(), newWebhookTemplate.trim(), token);
      setMintedWebhook({ name: created.name, token: created.token, url: created.url });
      setNewWebhookName("");
      setNewWebhookTemplate("");
      setWebhooks(await listWebhooks(token));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to create webhook");
    } finally {
      setCreatingWebhook(false);
    }
  }

  async function handleToggleWebhook(id: number, enabled: boolean) {
    if (!token) return;
    setError("");
    try {
      await updateWebhook(id, enabled, token);
      setWebhooks(await listWebhooks(token));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to update webhook");
    }
  }

  async function handleDeleteWebhook(id: number) {
    if (!token) return;
    setError("");
    try {
      await deleteWebhook(id, token);
      setWebhooks(await listWebhooks(token));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to delete webhook");
    }
  }

  async function handleCreatePhrase() {
    if (!token || !newPhrase.trim()) return;
    setCreatingPhrase(true);
    setError("");
    try {
      const brightness = newPhraseBrightness.trim() ? Number(newPhraseBrightness) : null;
      if (brightness !== null && (!Number.isInteger(brightness) || brightness < 1 || brightness > 100)) {
        throw new Error("Scene brightness must be a whole number from 1 to 100");
      }
      await createPhrase(newPhrase.trim(), newPhraseAction, newPhraseFilter.trim(), newPhraseSpotify.trim(), token, brightness, newPhraseColor.trim());
      setNewPhrase("");
      setNewPhraseFilter("");
      setNewPhraseSpotify("");
      setNewPhraseBrightness("");
      setNewPhraseColor("");
      setPhrases(await listPhrases(token));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to create phrase");
    } finally {
      setCreatingPhrase(false);
    }
  }

  async function handleCreateScene() {
    if (!token || !sceneName.trim() || !sceneTrigger.trim()) return;
    const actions: SceneAction[] = [{ kind: "lights", target: sceneLightTarget.trim(), action: sceneLightAction, brightness_pct: sceneLightAction === "on" && sceneBrightness ? Number(sceneBrightness) : null, rgb_color: sceneLightAction === "on" ? sceneColor.trim() : "" }];
    if (sceneSpotify.trim()) actions.push({ kind: "spotify", target: sceneSpotify.trim(), action: "play" });
    if (sceneApp) actions.push({ kind: "launch", target: sceneApp, action: "on" });
    setSceneBusy(true); setError("");
    try { await createScene(sceneName, sceneTrigger, actions, token); setScenes(await listScenes(token)); toast(`Saved ${sceneName}`, "success"); }
    catch (e) { setError(e instanceof Error ? e.message : "Failed to save scene"); }
    finally { setSceneBusy(false); }
  }

  async function handleDeletePhrase(id: number) {
    if (!token) return;
    setError("");
    try {
      await deletePhrase(id, token);
      setPhrases(await listPhrases(token));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to delete phrase");
    }
  }

  async function handleExportSetup() {
    if (!token) return;
    try {
      const blob = await exportPersonalSetup(token);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a"); link.href = url; link.download = "jarvis-personal-setup.json"; link.click(); URL.revokeObjectURL(url);
    } catch (e) { setError(e instanceof Error ? e.message : "Failed to export setup"); }
  }

  async function handleImportSetup(file: File | undefined) {
    if (!token || !file) return;
    try {
      const result = await importPersonalSetup(JSON.parse(await file.text()), token);
      setPhrases(await listPhrases(token));
      setError("");
      toast(`Imported ${result.phrases_imported} phrases and ${result.settings_imported} settings.`, "success");
    } catch (e) { setError(e instanceof Error ? e.message : "Failed to import setup"); }
    finally { if (importRef.current) importRef.current.value = ""; }
  }

  // Milestone AV — memory viewer/editor handlers. Every mutation refetches the
  // overview (simplest consistency; the panel is low-traffic).
  async function handleSaveFact(key: string) {
    if (!token) return;
    setError("");
    setMemoryBusy(true);
    try {
      await putFact(key, factDraft, token);
      setEditingFactKey(null);
      setMemoryData(await getMemoryOverview(token));
      toast("Fact saved", "success");
    } catch {
      setError("Failed to save the fact");
    } finally {
      setMemoryBusy(false);
    }
  }

  async function handleForgetFact(key: string) {
    if (!token) return;
    setError("");
    setMemoryBusy(true);
    try {
      await deleteFact(key, token);
      if (editingFactKey === key) setEditingFactKey(null);
      setMemoryData(await getMemoryOverview(token));
      toast("Fact forgotten", "success");
    } catch {
      setError("Failed to forget the fact");
    } finally {
      setMemoryBusy(false);
    }
  }

  async function handleSaveSummary() {
    if (!token || summaryDraft === null) return;
    setError("");
    setMemoryBusy(true);
    try {
      await putSummary(summaryDraft, token);
      setSummaryDraft(null);
      setMemoryData(await getMemoryOverview(token));
      toast("Summary saved", "success");
    } catch {
      setError("Failed to save the summary");
    } finally {
      setMemoryBusy(false);
    }
  }

  async function handleOpenNote(title: string) {
    if (!token) return;
    if (openNote?.title === title) {
      setOpenNote(null); // toggle closed, discarding any unsaved edit
      return;
    }
    setError("");
    try {
      setOpenNote(await getNote(title, token));
    } catch {
      setError("Failed to load the note");
    }
  }

  async function handleSaveNote() {
    if (!token || !openNote) return;
    setError("");
    setMemoryBusy(true);
    try {
      await putNote(openNote.title, openNote.body, token);
      setMemoryData(await getMemoryOverview(token));
      toast("Note saved", "success");
    } catch {
      setError("Failed to save the note");
    } finally {
      setMemoryBusy(false);
    }
  }

  async function handleDeleteNote(title: string) {
    if (!token) return;
    setError("");
    setMemoryBusy(true);
    try {
      await deleteNote(title, token);
      setOpenNote(null);
      setMemoryData(await getMemoryOverview(token));
      toast("Note deleted", "success");
    } catch {
      setError("Failed to delete the note");
    } finally {
      setMemoryBusy(false);
    }
  }

  async function handleOpenContact(name: string) {
    if (!token) return;
    if (openContact?.name === name) {
      setOpenContact(null);
      return;
    }
    setError("");
    try {
      setOpenContact(await getContact(name, token));
    } catch {
      setError("Failed to load the contact");
    }
  }

  async function handleSaveContact() {
    if (!token || !openContact) return;
    setError("");
    setMemoryBusy(true);
    try {
      await putContact(openContact, token);
      setMemoryData(await getMemoryOverview(token));
      toast("Contact saved", "success");
    } catch {
      setError("Failed to save the contact");
    } finally {
      setMemoryBusy(false);
    }
  }

  async function handleDeleteContact(name: string) {
    if (!token) return;
    setError("");
    setMemoryBusy(true);
    try {
      await deleteContact(name, token);
      setOpenContact(null);
      setMemoryData(await getMemoryOverview(token));
      toast("Contact deleted", "success");
    } catch {
      setError("Failed to delete the contact");
    } finally {
      setMemoryBusy(false);
    }
  }

  async function handleToggleRemoteRestrictions(checked: boolean) {
    if (!token) return;
    setError("");
    try {
      await putSetupConfig({ remote_tool_restrictions: checked }, token);
      setConfig(await getSetupConfig(token));
      toast("Setting updated", "success");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to update setting");
    }
  }

  async function handleToggleTaintRestrictions(checked: boolean) {
    if (!token) return;
    setError("");
    try {
      await putSetupConfig({ taint_tool_restrictions: checked }, token);
      setConfig(await getSetupConfig(token));
      toast("Setting updated", "success");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to update setting");
    }
  }

  async function handleGenerate2FA() {
    if (!token) return;
    setTwofaNote("");
    setTwofaCode("");
    try {
      setTwofaSetup(await generate2FA(token));
    } catch (e) {
      setTwofaNote(e instanceof Error ? e.message : "Failed to start 2FA setup");
    }
  }

  async function handleEnable2FA() {
    if (!token || !twofaSetup) return;
    setTwofaBusy(true);
    setTwofaNote("");
    try {
      await enable2FA(twofaSetup.secret, twofaCode.trim(), token);
      setTwofaSetup(null);
      setTwofaCode("");
      setStatus(await getSetupStatus(token));
      setTwofaNote("Two-factor authentication is now on.");
    } catch (e) {
      setTwofaNote(e instanceof Error ? e.message : "Failed to enable 2FA");
    } finally {
      setTwofaBusy(false);
    }
  }

  async function handleDisable2FA() {
    if (!token) return;
    setTwofaBusy(true);
    setTwofaNote("");
    try {
      await disable2FA(twofaCode.trim(), token);
      setTwofaCode("");
      setStatus(await getSetupStatus(token));
      setTwofaNote("Two-factor authentication is off.");
    } catch (e) {
      setTwofaNote(e instanceof Error ? e.message : "Failed to disable 2FA");
    } finally {
      setTwofaBusy(false);
    }
  }

  function renderConfigSection(section: SectionDef) {
    // Same provider-conditional rendering the setup wizard's Brain step does —
    // an unsaved dropdown change (edited) switches the visible fields live.
    const provider = String(edited.llm_provider ?? config?.llm_provider?.value ?? "claude");
    const fields = section.fields.filter((f) => !f.providers || f.providers.includes(provider));
    return (
      <section id={sectionId(section.title)} key={section.title} className="surface-card scroll-mt-4 p-5 space-y-3">
        <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// {section.title}</h2>
        <div className="grid gap-3 sm:grid-cols-2">
          {fields.map((f) => {
            const cfg = config?.[f.name];
            return (
              <label key={f.name} className="block space-y-1">
                <span className="text-[10px] text-zinc-500 uppercase tracking-wider">
                  {f.label}
                </span>
                {f.kind === "select" ? (
                  <select
                    value={String(fieldValue(f))}
                    onChange={(e) => setEdited((prev) => ({ ...prev, [f.name]: e.target.value }))}
                    className={INPUT_CLASS}
                  >
                    {f.options!.map((o) => (
                      <option key={o} value={o} className="bg-zinc-900">
                        {o}
                      </option>
                    ))}
                  </select>
                ) : f.kind === "checkbox" ? (
                  <span className="flex h-9 items-center">
                    <input
                      type="checkbox"
                      checked={Boolean(fieldValue(f))}
                      onChange={(e) => setEdited((prev) => ({ ...prev, [f.name]: e.target.checked }))}
                      className="h-4 w-4 accent-accent"
                    />
                  </span>
                ) : (
                  <input
                    type={f.kind}
                    value={String(fieldValue(f))}
                    placeholder={cfg?.secret ? String(cfg.value || "not set") : undefined}
                    onChange={(e) => setEdited((prev) => ({ ...prev, [f.name]: e.target.value }))}
                    className={INPUT_CLASS}
                  />
                )}
              </label>
            );
          })}
        </div>
        {section.spotify && (
          <div className="flex items-center gap-3">
            <button
              onClick={handleSpotifyConnect}
              disabled={!status?.spotify.credentials || jobs.spotify_oauth?.status === "running"}
              className={BUTTON_CLASS}
            >
              {jobs.spotify_oauth?.status === "running"
                ? "Waiting for browser..."
                : status?.spotify.connected
                  ? "Reconnect Spotify"
                  : "Connect Spotify"}
            </button>
            {jobs.spotify_oauth?.status === "error" && (
              <span className="text-xs text-red-300">{jobs.spotify_oauth.detail}</span>
            )}
            {jobs.spotify_oauth?.status === "done" && (
              <span className="text-xs text-zinc-300">connected</span>
            )}
          </div>
        )}
        {section.title === "Native voice" && status?.voice.local && (
          <div className="flex items-center justify-between gap-3 rounded-lg border border-line px-3 py-2 text-xs">
            <span className="text-zinc-300">
              Microphone loop: <span className={status.voice.local.state === "error" ? "text-red-300" : "text-accent"}>{status.voice.local.state}</span>
            </span>
            {status.voice.local.detail && (
              <span className="max-w-[60%] truncate text-zinc-500" title={status.voice.local.detail}>{status.voice.local.detail}</span>
            )}
          </div>
        )}
        {section.title === "Native voice" && (
          <div className="space-y-3">
          <div className="rounded-lg border border-cyan-900/40 bg-cyan-950/15 px-3 py-2 text-xs text-zinc-400"><span className="text-cyan-300">Hands-free safety:</span> Jarvis asks before launching an app or changing this PC. Answer “confirm” or “yes” to proceed, or “cancel”/“no” to stop. For calibration, run the microphone check in normal room noise, then adjust the wake threshold only if you see false wakes or misses.</div>
          <div className="flex items-center gap-3">
            <button
              onClick={() => handleInstall("voice_check")}
              disabled={jobs.voice_check?.status === "running"}
              className={BUTTON_CLASS}
            >
              {jobs.voice_check?.status === "running" ? "Listening…" : "Test microphone & wake word"}
            </button>
            {jobs.voice_check?.detail && (
              <span className={`text-xs ${jobs.voice_check.status === "error" ? "text-red-300" : "text-zinc-500"}`}>
                {jobs.voice_check.detail}
              </span>
            )}
          </div>
          </div>
        )}
      </section>
    );
  }

  const sectionEls = (id: string) =>
    (TABS.find((t) => t.id === id)?.sections ?? []).map((title) => renderConfigSection(SECTION_MAP[title]));

  const searchResults = useMemo(() => {
    const query = settingsQuery.trim().toLowerCase();
    if (!query) return [];
    return TABS.flatMap((tab) => {
      const sections = tab.sections.map((title) => {
        const section = SECTION_MAP[title];
        return {
          tab: tab.id,
          tabLabel: tab.label,
          title,
          haystack: `${tab.label} ${title} ${section.fields.map((item) => `${item.label} ${item.name}`).join(" ")}`.toLowerCase(),
        };
      });
      return [
        { tab: tab.id, tabLabel: tab.label, title: `${tab.label} overview`, haystack: `${tab.label} ${tab.id}`.toLowerCase() },
        ...sections,
      ];
    }).filter((result) => result.haystack.includes(query)).slice(0, 8);
  }, [settingsQuery]);

  const pendingRestartFields = Object.keys(edited).filter((name) => config?.[name]?.restart_required);
  const restartSummaryFields = [...new Set([...restartFields, ...pendingRestartFields])];

  if (!token) return null;

  return (
    <div className="app-viewport flex bg-app-bg text-zinc-100">
      <a href="#main" className="skip-link">Skip to main content</a>
      <Sidebar
        connected={health !== null}
        timers={shell.scheduledState.timers.map((t) => ({ id: t.id, label: t.label, endsAt: t.ends_at }))}
        queuedMsgs={[]}
        sessions={shell.sessions}
        activeSessionId={activeSessionId}
        onSelectSession={(id) => { localStorage.setItem("session", id); router.push("/"); }}
        onNewChat={() => { localStorage.setItem("session", crypto.randomUUID()); router.push("/"); }}
        onRenameSession={shell.handleRenameSession}
        onDeleteSession={shell.handleDeleteSession}
        onSearchSessions={shell.handleSearchSessions}
        unreadActivity={shell.activityState.unread_count}
        runningTasks={shell.activityState.running_tasks.length}
        scheduledCount={shell.scheduledState.reminders.length + shell.scheduledState.schedules.length + shell.scheduledState.timers.length}
        onHelp={() => setHelpOpen(true)}
        onActivity={shell.openActivity}
        onScheduled={shell.openScheduled}
        onReclaimQueued={() => {}}
        onSignOut={() => { localStorage.removeItem("token"); router.replace("/login"); }}
      />
      <ActivityCenter
        open={shell.activityOpen}
        items={shell.activityState.items}
        runningTasks={shell.activityState.running_tasks}
        currentStatus="Idle"
        onClose={shell.closeActivity}
        onDismiss={shell.handleDismissActivity}
        onEnableNotifications={shell.enableNotifications}
      />
      <ScheduledCenter
        open={shell.scheduledOpen}
        reminders={shell.scheduledState.reminders}
        schedules={shell.scheduledState.schedules}
        timers={shell.scheduledState.timers}
        onClose={shell.closeScheduled}
        onCancelReminder={shell.handleCancelReminder}
        onToggleSchedule={shell.handleToggleSchedule}
        onDeleteSchedule={shell.handleDeleteSchedule}
      />
      <HelpModal open={helpOpen} onClose={() => setHelpOpen(false)} setupStatus={status} />
    <main id="main" tabIndex={-1} className="min-w-0 flex-1 overflow-y-auto text-zinc-100">
      <div className="mx-auto max-w-3xl px-4 pb-28 pt-16 sm:pt-6 space-y-4">
        <header className="surface-card flex items-center justify-between px-4 py-3">
          <span className="text-base tracking-widest text-zinc-200">
            JARVIS <span className="text-zinc-500">// SETTINGS</span>
            {health && (
              <span className="ml-3 text-[10px] tracking-normal text-zinc-600 normal-case">
                {health.version === "dev"
                  ? "dev build"
                  : `v${health.version}${health.build_date ? ` · ${health.build_date}` : ""}`}
              </span>
            )}
            {health?.update?.available && (
              <a
                href={health.update.url || undefined}
                target="_blank"
                rel="noreferrer"
                className="ml-3 text-[10px] tracking-normal text-zinc-300 normal-case underline hover:text-zinc-100"
              >
                update available: v{health.update.latest} →
              </a>
            )}
          </span>
          <Link
            href="/"
            className="text-xs text-zinc-500 hover:text-zinc-200 transition-colors uppercase tracking-wide"
          >
            back to chat
          </Link>
        </header>

        {restartSummaryFields.length > 0 && (
          <div className="rounded-xl border border-amber-700/40 bg-amber-950/20 px-4 py-3 text-xs text-amber-200">
            <span className="uppercase tracking-[0.2em] ">Restart required</span>
            <span className="text-amber-200/80"> — {pendingRestartFields.length > 0 ? "save these changes, then " : ""}quit Jarvis from its tray icon and open it again for these to take effect: {restartSummaryFields.join(", ")}</span>
          </div>
        )}

        {error && (
          <div className="rounded-xl border border-amber-700/40 bg-amber-950/20 px-4 py-3 text-xs text-red-300">
            {error}
          </div>
        )}

        <section className="surface-card p-3 space-y-2">
          <label className="block">
            <span className="sr-only">Search settings</span>
            <input
              type="search"
              value={settingsQuery}
              onChange={(event) => setSettingsQuery(event.target.value)}
              placeholder="Search settings..."
              className={INPUT_CLASS}
            />
          </label>
          {settingsQuery.trim() && (
            <div className="grid gap-1 sm:grid-cols-2" role="list" aria-label="Settings search results">
              {searchResults.length > 0 ? searchResults.map((result) => (
                <button
                  key={`${result.tab}-${result.title}`}
                  onClick={() => selectTab(result.tab, SECTION_MAP[result.title] ? result.title : undefined)}
                  className="rounded-lg border border-line px-3 py-2 text-left text-xs text-zinc-300 hover:border-zinc-600 hover:text-zinc-100"
                >
                  <span className="block text-zinc-100">{result.title}</span>
                  <span className="text-[10px] uppercase tracking-wider text-zinc-600">{result.tabLabel}</span>
                </button>
              )) : <p className="px-2 py-1 text-xs text-zinc-500">No matching settings.</p>}
            </div>
          )}
        </section>

        <nav className="surface-card flex flex-wrap gap-1 p-1.5" aria-label="Settings categories">
          {TABS.map((t) => (
            <button
              key={t.id}
              onClick={() => selectTab(t.id)}
              className={`px-3 py-2 text-[11px] uppercase tracking-[0.2em] rounded-lg transition-colors cursor-pointer ${
                activeTab === t.id
                  ? "border border-zinc-100 bg-zinc-100 text-zinc-900"
                  : "border border-transparent text-zinc-500 hover:text-zinc-200"
              }`}
            >
              {t.label}
            </button>
          ))}
        </nav>

        {activeTab === "integrations" && status && (
          <section className="surface-card p-5 space-y-3">
            <div className="flex items-start justify-between gap-4">
              <div>
                <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Optional setup checklist</h2>
                <p className="mt-2 text-xs text-zinc-400">Add only what is useful. Leave and resume this checklist at any time.</p>
              </div>
              <Link href="/setup?step=2" className={BUTTON_CLASS}>Guided setup</Link>
            </div>
            <div className="flex flex-wrap gap-2">
              <Pill ok={status.email.configured} label="Email" />
              <Pill ok={status.github.configured} label="GitHub" />
              <Pill ok={status.spotify.connected} label="Spotify" />
              <Pill ok={status.telegram.paired} label="Telegram" />
              <Pill ok={status.voice.kokoro || status.voice.piper} label="Voice" />
              <Pill ok={status.voice.wakeword} label="Wake word" />
              <Pill ok={status.playwright.chromium} label="Browser" />
            </div>
          </section>
        )}

        {/* Config sections for the active tab. System renders its config lower,
            after its diagnostics panels. */}
        {activeTab !== "system" && sectionEls(activeTab)}

        {/* Memory viewer/editor (Milestone AV) — creation stays chat-driven;
            this manages what exists. */}
        {activeTab === "memory" && (
          <>
            <section className="surface-card p-5 space-y-3"><div className="flex items-center justify-between"><h2 className="text-[10px] uppercase tracking-[0.25em] text-zinc-500">// Memory dashboard</h2><button onClick={() => token && getMemoryDashboard(token).then(setMemoryDashboard)} className="text-[10px] uppercase tracking-wider text-zinc-500">refresh</button></div><div className="grid gap-3 lg:grid-cols-2"><div><p className="text-xs text-zinc-300">Pinned and preferences</p><div className="mt-2 space-y-2">{memoryDashboard?.facts.slice(0, 8).map((fact) => <div key={fact.key} className="flex gap-2 rounded border border-line p-2"><div className="min-w-0 flex-1"><p className="text-xs text-zinc-200">{fact.key}</p><p className="truncate text-[10px] text-zinc-500">{fact.value}</p></div><button onClick={() => token && pinMemoryFact(fact.key, !fact.pinned, token).then(() => getMemoryDashboard(token).then(setMemoryDashboard))} className="text-[10px] text-cyan-300">{fact.pinned ? "Unpin" : "Pin"}</button></div>) || <p className="text-xs text-zinc-600">No saved facts yet.</p>}</div></div><div><p className="text-xs text-zinc-300">Recent Jarvis decisions</p><div className="mt-2 space-y-2">{memoryDashboard?.recent_decisions.slice(0, 5).map((decision, index) => <div key={index} className="rounded border border-line p-2"><p className="line-clamp-3 text-xs text-zinc-300">{decision.content}</p><p className="mt-1 text-[10px] text-zinc-600">{decision.created_at}</p></div>) || <p className="text-xs text-zinc-600">No decisions recorded yet.</p>}</div></div></div></section>
            <section className="surface-card p-5 space-y-3">
              <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Facts</h2>
              <p className="text-[10px] text-zinc-500">
                What Jarvis has saved about you. To add one, just tell Jarvis in chat
                (&quot;remember that ...&quot;).
              </p>
              {!memoryData ? (
                <div className="hud-loader h-1.5 w-full rounded-lg" />
              ) : Object.keys(memoryData.facts).length === 0 ? (
                <p className="text-[10px] text-zinc-600">Nothing saved yet — ask Jarvis to remember something.</p>
              ) : (
                <div className="space-y-2">
                  {Object.entries(memoryData.facts).map(([key, value]) => (
                    <div
                      key={key}
                      className="flex items-center justify-between gap-3 border border-line rounded-lg px-3 py-2.5"
                    >
                      <span className="text-xs text-zinc-100 min-w-0 flex-1">
                        {key}
                        {editingFactKey === key ? (
                          <input
                            value={factDraft}
                            onChange={(e) => setFactDraft(e.target.value)}
                            className={`${INPUT_CLASS} mt-1`}
                            autoFocus
                          />
                        ) : (
                          <span className="text-[10px] text-zinc-600 block truncate">{value}</span>
                        )}
                      </span>
                      <span className="flex items-center gap-2 shrink-0">
                        {editingFactKey === key ? (
                          <>
                            <button onClick={() => handleSaveFact(key)} disabled={memoryBusy} className={BUTTON_CLASS}>
                              Save
                            </button>
                            <button onClick={() => setEditingFactKey(null)} className={BUTTON_CLASS}>
                              Cancel
                            </button>
                          </>
                        ) : (
                          <>
                            <button
                              onClick={() => { setEditingFactKey(key); setFactDraft(value); }}
                              className={BUTTON_CLASS}
                            >
                              Edit
                            </button>
                            <button onClick={() => handleForgetFact(key)} disabled={memoryBusy} className={BUTTON_CLASS}>
                              Forget
                            </button>
                          </>
                        )}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </section>

            <section className="surface-card p-5 space-y-3">
              <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Conversation summary</h2>
              <p className="text-[10px] text-zinc-500">
                Jarvis maintains this automatically as chats age out of the recent window. Edits
                stay until it next folds in new conversation.
              </p>
              {!memoryData ? (
                <div className="hud-loader h-1.5 w-full rounded-lg" />
              ) : (
                <>
                  <textarea
                    value={summaryDraft ?? memoryData.summary}
                    onChange={(e) => setSummaryDraft(e.target.value)}
                    rows={6}
                    placeholder="(no summary yet — it appears once enough conversation has accumulated)"
                    className={`${INPUT_CLASS} resize-y`}
                  />
                  <button
                    onClick={handleSaveSummary}
                    disabled={memoryBusy || summaryDraft === null || summaryDraft === memoryData.summary}
                    className={BUTTON_CLASS}
                  >
                    Save summary
                  </button>
                </>
              )}
            </section>

            <section className="surface-card p-5 space-y-3">
              <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Notes</h2>
              {!memoryData ? (
                <div className="hud-loader h-1.5 w-full rounded-lg" />
              ) : memoryData.notes.length === 0 ? (
                <p className="text-[10px] text-zinc-600">No notes yet — ask Jarvis to take one.</p>
              ) : (
                <div className="space-y-2">
                  {memoryData.notes.map((n) => (
                    <div key={n.id} className="border border-line rounded-lg">
                      <button
                        onClick={() => handleOpenNote(n.title)}
                        className="w-full text-left px-3 py-2.5 text-xs text-zinc-100 cursor-pointer hover:text-zinc-200 transition-colors"
                      >
                        {n.title}
                        <span className="float-right text-zinc-600">{openNote?.title === n.title ? "−" : "+"}</span>
                      </button>
                      {openNote?.title === n.title && (
                        <div className="px-3 pb-3 space-y-2">
                          <textarea
                            value={openNote.body}
                            onChange={(e) => setOpenNote({ ...openNote, body: e.target.value })}
                            rows={4}
                            className={`${INPUT_CLASS} resize-y`}
                          />
                          <div className="flex gap-2">
                            <button onClick={handleSaveNote} disabled={memoryBusy} className={BUTTON_CLASS}>
                              Save
                            </button>
                            <button onClick={() => handleDeleteNote(n.title)} disabled={memoryBusy} className={BUTTON_CLASS}>
                              Delete
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </section>

            <section className="surface-card p-5 space-y-3">
              <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Contacts</h2>
              {!memoryData ? (
                <div className="hud-loader h-1.5 w-full rounded-lg" />
              ) : memoryData.contacts.length === 0 ? (
                <p className="text-[10px] text-zinc-600">No contacts yet — tell Jarvis about someone.</p>
              ) : (
                <div className="space-y-2">
                  {memoryData.contacts.map((c) => (
                    <div key={c.id} className="border border-line rounded-lg">
                      <button
                        onClick={() => handleOpenContact(c.name)}
                        className="w-full text-left px-3 py-2.5 text-xs text-zinc-100 cursor-pointer hover:text-zinc-200 transition-colors"
                      >
                        {c.name}
                        {c.relationship && <span className="text-[10px] text-zinc-600 ml-2">{c.relationship}</span>}
                        <span className="float-right text-zinc-600">{openContact?.name === c.name ? "−" : "+"}</span>
                      </button>
                      {openContact?.name === c.name && (
                        <div className="px-3 pb-3 space-y-2">
                          <div className="grid gap-2 sm:grid-cols-2">
                            <input
                              placeholder="Email"
                              value={openContact.email}
                              onChange={(e) => setOpenContact({ ...openContact, email: e.target.value })}
                              className={INPUT_CLASS}
                            />
                            <input
                              placeholder="Phone"
                              value={openContact.phone}
                              onChange={(e) => setOpenContact({ ...openContact, phone: e.target.value })}
                              className={INPUT_CLASS}
                            />
                            <input
                              placeholder="Relationship"
                              value={openContact.relationship}
                              onChange={(e) => setOpenContact({ ...openContact, relationship: e.target.value })}
                              className={INPUT_CLASS}
                            />
                            <input
                              placeholder="Notes"
                              value={openContact.notes}
                              onChange={(e) => setOpenContact({ ...openContact, notes: e.target.value })}
                              className={INPUT_CLASS}
                            />
                          </div>
                          <div className="flex gap-2">
                            <button onClick={handleSaveContact} disabled={memoryBusy} className={BUTTON_CLASS}>
                              Save
                            </button>
                            <button onClick={() => handleDeleteContact(c.name)} disabled={memoryBusy} className={BUTTON_CLASS}>
                              Delete
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </section>
          </>
        )}

        {/* Integration status */}
        {activeTab === "system" && (
        <section className="surface-card p-5 space-y-3">
          <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// System status</h2>
          {status ? (
            <div className="flex flex-wrap gap-2">
              <Pill ok={status.llm.credentials} label={`LLM · ${status.llm.provider}`} />
              <Pill ok={status.ollama.reachable} label="Ollama" />
              <Pill ok={status.email.configured} label="Email" />
              <Pill ok={status.github.configured} label="GitHub" />
              <Pill ok={status.discord.configured} label="Discord" />
              <Pill ok={status.homeassistant.configured} label="Home Assistant" />
              <Pill ok={status.spotify.connected} label="Spotify" />
              <Pill ok={status.calendar.configured} label="Calendar" />
              <Pill ok={status.weather.configured} label="Weather" />
              <Pill ok={status.voice.kokoro || status.voice.piper} label="Voice" />
              <Pill ok={status.voice.wakeword} label="Wake word" />
              <Pill ok={status.playwright.chromium} label="Browser" />
            </div>
          ) : (
            <div className="hud-loader h-1.5 w-full rounded-lg" />
          )}
        </section>
        )}

        {/* Security */}
        {activeTab === "security" && (
        <section className="surface-card p-5 space-y-3">
          <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Security</h2>
          {status?.needs_onboarding && (
            <p className="text-xs text-amber-300 ">
              Default credentials are still active — set a real password.
            </p>
          )}
          <form onSubmit={handleSecure} className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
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
            </div>
            {secureNote && <p className="text-xs text-zinc-300">{secureNote}</p>}
            <button type="submit" disabled={securing || !newPassword} className={BUTTON_CLASS}>
              {securing ? "Updating..." : "Update password + JWT secret"}
            </button>
          </form>

          <div className="border-t border-line pt-3 space-y-2">
            <label className="flex items-start gap-3">
              <input
                type="checkbox"
                checked={Boolean(config?.remote_tool_restrictions?.value ?? true)}
                onChange={(e) => handleToggleRemoteRestrictions(e.target.checked)}
                className="mt-0.5 h-4 w-4 accent-accent"
              />
              <span className="text-xs text-zinc-100">
                Block host tools from remote connections
                <span className="block text-[10px] text-zinc-500">
                  Refuse run_code, run_shell, write_file and open_app when a chat arrives through
                  the public tunnel, even with a valid token.
                </span>
              </span>
            </label>
            <label className="flex items-start gap-3">
              <input
                type="checkbox"
                checked={Boolean(config?.taint_tool_restrictions?.value ?? true)}
                onChange={(e) => handleToggleTaintRestrictions(e.target.checked)}
                className="mt-0.5 h-4 w-4 accent-accent"
              />
              <span className="text-xs text-zinc-100">
                Guard web fetches after untrusted content
                <span className="block text-[10px] text-zinc-500">
                  Once a web page, search result or email has been read in a turn, further
                  web_search / read_page calls ask for approval — blocks prompt-injection
                  data exfiltration.
                </span>
              </span>
            </label>
          </div>

          <div className="border-t border-line pt-3 space-y-2">
            <div className="flex items-center gap-2">
              <span className="text-[10px] text-zinc-500 uppercase tracking-wider">
                Two-factor authentication
              </span>
              <Pill ok={Boolean(status?.twofa.enabled)} label={status?.twofa.enabled ? "on" : "off"} />
            </div>
            {status?.twofa.enabled ? (
              <div className="flex items-center gap-3">
                <input
                  type="text"
                  inputMode="numeric"
                  placeholder="Current code to disable"
                  value={twofaCode}
                  onChange={(e) => setTwofaCode(e.target.value)}
                  className={INPUT_CLASS}
                />
                <button onClick={handleDisable2FA} disabled={twofaBusy || !twofaCode.trim()} className={BUTTON_CLASS}>
                  {twofaBusy ? "..." : "Disable"}
                </button>
              </div>
            ) : twofaSetup ? (
              <div className="space-y-2">
                <p className="text-[10px] text-zinc-500">
                  Scan this in an authenticator app (or enter the secret manually), then confirm with a code.
                </p>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={twofaSetup.qr} alt="2FA QR code" className="h-40 w-40 rounded-lg bg-white p-1" />
                <code className="block break-all text-[11px] text-zinc-300 bg-zinc-900 rounded-lg px-2 py-1.5">
                  {twofaSetup.secret}
                </code>
                <div className="flex items-center gap-3">
                  <input
                    type="text"
                    inputMode="numeric"
                    placeholder="6-digit code"
                    value={twofaCode}
                    onChange={(e) => setTwofaCode(e.target.value)}
                    className={INPUT_CLASS}
                  />
                  <button onClick={handleEnable2FA} disabled={twofaBusy || !twofaCode.trim()} className={BUTTON_CLASS}>
                    {twofaBusy ? "..." : "Confirm"}
                  </button>
                </div>
              </div>
            ) : (
              <button onClick={handleGenerate2FA} className={BUTTON_CLASS}>
                Set up 2FA
              </button>
            )}
            {twofaNote && <p className="text-xs text-zinc-300">{twofaNote}</p>}
          </div>
        </section>
        )}

        {/* Installers */}
        {activeTab === "system" && (
        <section className="surface-card p-5 space-y-3">
          <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Components</h2>
          <div className="space-y-2">
            {INSTALLERS.map((inst) => {
              const job = jobs[inst.name];
              const installed = status ? inst.installed(status) : false;
              const running = job?.status === "running";
              const blocked = inst.needsOllama && status ? !status.ollama.reachable : false;
              return (
                <div key={inst.name} className="border border-line rounded-lg px-3 py-2.5 space-y-1.5">
                  <div className="flex items-center justify-between gap-3">
                    <span className="text-xs text-zinc-100">{inst.label}</span>
                    {installed && !running ? (
                      <span className="text-[10px] text-zinc-200 uppercase tracking-wider">✓ installed</span>
                    ) : running ? (
                      <span className="text-[10px] text-zinc-300 uppercase tracking-wider">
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
                      <div className="h-1.5 w-full rounded-lg bg-zinc-900">
                        <div
                          className="h-full rounded-lg bg-zinc-400 transition-all"
                          style={{ width: `${job.progress}%` }}
                        />
                      </div>
                    ) : (
                      <div className="hud-loader h-1.5 w-full rounded-lg" />
                    ))}
                  {running && job.detail && (
                    <p className="text-[10px] text-zinc-500 truncate">{job.detail}</p>
                  )}
                  {job?.status === "error" && (
                    <p className="text-[10px] text-red-300 truncate">{job.detail}</p>
                  )}
                </div>
              );
            })}
          </div>
        </section>
        )}

        {/* Voice satellites (Milestone F) */}
        {activeTab === "voice" && (
        <section className="surface-card p-5 space-y-3">
          <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Satellites</h2>
          <p className="text-[10px] text-zinc-500">
            Mint a token for a voice satellite (a Raspberry Pi running the client in{" "}
            <span className="text-zinc-400">satellite/</span>). Paste it into that device&apos;s
            config as JARVIS_DEVICE_TOKEN. The token is shown once.
          </p>
          <div className="flex items-center gap-3">
            <input
              type="text"
              placeholder="Satellite name (e.g. living room)"
              value={newDeviceName}
              onChange={(e) => setNewDeviceName(e.target.value)}
              className={INPUT_CLASS}
            />
            <button
              onClick={handleCreateDevice}
              disabled={creatingDevice || !newDeviceName.trim()}
              className={BUTTON_CLASS}
            >
              {creatingDevice ? "Adding..." : "Add"}
            </button>
          </div>
          {mintedToken && (
            <div className="border border-zinc-600 rounded-lg p-3 space-y-1.5">
              <p className="text-[10px] text-zinc-200 uppercase tracking-wider">
                Token for {mintedToken.name} — copy it now, it won&apos;t be shown again
              </p>
              <code className="block break-all text-[11px] text-zinc-300 bg-zinc-900 rounded-lg px-2 py-1.5">
                {mintedToken.token}
              </code>
              <button type="button" onClick={() => copySecret(mintedToken.token, "Satellite token")} className={BUTTON_CLASS}>Copy token</button>
            </div>
          )}
          <div className="space-y-2">
            {devices.length === 0 ? (
              <p className="text-[10px] text-zinc-600">No satellites yet.</p>
            ) : (
              devices.map((d) => (
                <div
                  key={d.id}
                  className="flex items-center justify-between gap-3 border border-line rounded-lg px-3 py-2.5"
                >
                  <span className="text-xs text-zinc-100">
                    {d.name}
                    <span className="text-[10px] text-zinc-600"> · {d.created_at}</span>
                  </span>
                  <button onClick={() => handleRevokeDevice(d.id)} className={BUTTON_CLASS}>
                    Revoke
                  </button>
                </div>
              ))
            )}
          </div>
        </section>
        )}

        {/* Setup health (Milestone AC) */}
        {activeTab === "system" && (
        <section className="surface-card p-5 space-y-3">
          <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Setup health</h2>
          {/* Plain-words "is Jarvis OK?" + a one-click dump to report problems */}
          <div className="flex items-center justify-between gap-3 rounded-lg border border-line px-3 py-2.5">
            <span className="text-xs">
              {!status ? (
                <span className="text-zinc-500">Checking status…</span>
              ) : (status.llm.provider === "ollama"
                  ? status.ollama.reachable && status.ollama.chat_model_pulled
                  : status.llm.credentials) ? (
                <span className="text-zinc-300">✓ Jarvis is ready.</span>
              ) : (
                <span className="text-amber-300">⚠ No AI brain set up yet — configure one in the LLM section above.</span>
              )}
            </span>
            <button onClick={handleCopyDiagnostics} className={BUTTON_CLASS}>
              {copied ? "Copied!" : "Copy diagnostics"}
            </button>
          </div>
          <p className="text-[10px] text-zinc-500">
            Each Test makes one real call to the integration and reports the actual error.
            “Copy diagnostics” grabs version + recent logs to paste when reporting a problem.
          </p>
          <div className="space-y-2">
            {HEALTH_ROWS.map((row) => {
              const configured = status ? row.configured(status) : false;
              const t = tests[row.name];
              return (
                <div
                  key={row.name}
                  className="flex items-center justify-between gap-3 border border-line rounded-lg px-3 py-2.5"
                >
                  <span className="text-xs text-zinc-100 min-w-0">
                    {row.label}
                    <span className="text-[10px] block">
                      <span className={configured ? "text-zinc-400" : "text-zinc-600"}>
                        {configured ? "configured" : "not configured"}
                      </span>
                      {t && t !== "running" && (
                        <span className={t.ok ? " text-zinc-300" : " text-red-300"}>
                          {" · "}{t.ok ? "✓" : "✗"} {t.detail}
                        </span>
                      )}
                      {t === "running" && <span className="text-zinc-300"> · testing…</span>}
                    </span>
                  </span>
                  <button
                    onClick={() => handleRunTest(row.name)}
                    disabled={tests[row.name] === "running"}
                    className={BUTTON_CLASS}
                  >
                    Test
                  </button>
                </div>
              );
            })}
          </div>
        </section>
        )}

        {/* System config sections (backups, advanced) render after diagnostics. */}
        {activeTab === "system" && sectionEls("system")}

        {/* Recurring scheduled tasks (Milestone Z) */}
        {activeTab === "automation" && (
        <section className="surface-card p-5 space-y-3">
          <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Scheduled tasks</h2>
          <p className="text-[10px] text-zinc-500">
            Recurring background tasks. Create them in chat (&quot;every Friday, summarize my
            week&apos;s spending&quot;) — pause or delete them here.
          </p>
          <div className="space-y-2">
            {schedules.length === 0 ? (
              <p className="text-[10px] text-zinc-600">No schedules yet.</p>
            ) : (
              schedules.map((s) => (
                <div
                  key={s.id}
                  className="flex items-center justify-between gap-3 border border-line rounded-lg px-3 py-2.5"
                >
                  <span className="text-xs text-zinc-100 min-w-0">
                    {s.prompt}
                    <span className="text-[10px] text-zinc-600 block">
                      {s.schedule} · next {s.next_run_at}
                      {!s.enabled && " · paused"}
                    </span>
                  </span>
                  <span className="flex items-center gap-2 shrink-0">
                    <button
                      onClick={() => handleToggleSchedule(s.id, !s.enabled)}
                      className={BUTTON_CLASS}
                    >
                      {s.enabled ? "Pause" : "Resume"}
                    </button>
                    <button onClick={() => handleDeleteSchedule(s.id)} className={BUTTON_CLASS}>
                      Delete
                    </button>
                  </span>
                </div>
              ))
            )}
          </div>
        </section>
        )}

        {/* Webhook ingress (Milestone AL) */}
        {activeTab === "automation" && (
        <section className="surface-card p-5 space-y-3">
          <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Webhooks</h2>
          <p className="text-[10px] text-zinc-500">
            Let an external system (a Home Assistant automation, a GitHub webhook, an IFTTT/Tasker
            call) trigger Jarvis. Each hook is a prompt run in a contained loop — no gated tools, the
            payload treated as untrusted. POST to <span className="text-zinc-400">/hooks/&lt;name&gt;</span>{" "}
            with the token as a Bearer header. Use <span className="text-zinc-400">{"{payload}"}</span> in
            the template to place the request body. The token is shown once.
          </p>
          <div className="space-y-2">
            <input
              type="text"
              placeholder="Hook name (lowercase, e.g. door-open)"
              value={newWebhookName}
              onChange={(e) => setNewWebhookName(e.target.value)}
              className={INPUT_CLASS}
            />
            <textarea
              placeholder="Prompt template, e.g. The front door just opened. Announce it. Details: {payload}"
              value={newWebhookTemplate}
              onChange={(e) => setNewWebhookTemplate(e.target.value)}
              rows={2}
              className={`${INPUT_CLASS} resize-y`}
            />
            <button
              onClick={handleCreateWebhook}
              disabled={creatingWebhook || !newWebhookName.trim() || !newWebhookTemplate.trim()}
              className={BUTTON_CLASS}
            >
              {creatingWebhook ? "Adding..." : "Add hook"}
            </button>
          </div>
          {mintedWebhook && (
            <div className="border border-zinc-600 rounded-lg p-3 space-y-1.5">
              <p className="text-[10px] text-zinc-200 uppercase tracking-wider">
                Token for {mintedWebhook.name} — copy it now, it won&apos;t be shown again
              </p>
              <code className="block break-all text-[11px] text-zinc-300 bg-zinc-900 rounded-lg px-2 py-1.5">
                {mintedWebhook.token}
              </code>
              <button type="button" onClick={() => copySecret(mintedWebhook.token, "Webhook token")} className={BUTTON_CLASS}>Copy token</button>
              <p className="text-[10px] text-zinc-500">
                POST to <span className="text-zinc-400">{mintedWebhook.url}</span>
              </p>
            </div>
          )}
          <div className="space-y-2">
            {webhooks.length === 0 ? (
              <p className="text-[10px] text-zinc-600">No webhooks yet.</p>
            ) : (
              webhooks.map((w) => (
                <div
                  key={w.id}
                  className="flex items-center justify-between gap-3 border border-line rounded-lg px-3 py-2.5"
                >
                  <span className="text-xs text-zinc-100 min-w-0">
                    /hooks/{w.name}
                    <span className="text-[10px] text-zinc-600 block truncate">
                      {w.prompt_template}
                      {!w.enabled && " · paused"}
                    </span>
                  </span>
                  <span className="flex items-center gap-2 shrink-0">
                    <button
                      onClick={() => handleToggleWebhook(w.id, !w.enabled)}
                      className={BUTTON_CLASS}
                    >
                      {w.enabled ? "Pause" : "Resume"}
                    </button>
                    <button onClick={() => handleDeleteWebhook(w.id)} className={BUTTON_CLASS}>
                      Delete
                    </button>
                  </span>
                </div>
              ))
            )}
          </div>
        </section>
        )}

        {/* Custom zero-LLM voice/chat phrases */}
        {activeTab === "automation" && (
        <section className="surface-card p-5 space-y-3"><h2 className="text-[10px] uppercase tracking-[0.25em] text-zinc-500">// Dorm routines</h2><p className="text-[10px] text-zinc-500">Enabled routines are kept editable. Link each one to a saved scene, then test it here before relying on its schedule or presence condition.</p><div className="space-y-2">{routines.map((routine) => <div key={routine.id} className="grid gap-2 rounded-lg border border-line p-3 sm:grid-cols-[1fr_1fr_1fr_auto_auto]"><div><p className="text-xs text-zinc-100">{routine.name}</p><label className="mt-1 flex items-center gap-1 text-[10px] text-zinc-500"><input type="checkbox" checked={routine.enabled} onChange={(e) => { const next = {...routine, enabled: e.target.checked}; setRoutines((rows) => rows.map((row) => row.id === routine.id ? next : row)); void updateRoutine(next, token!).catch((err) => setError(err.message)); }} /> enabled</label></div><input value={routine.scene_trigger} onChange={(e) => setRoutines((rows) => rows.map((row) => row.id === routine.id ? {...row, scene_trigger: e.target.value} : row))} onBlur={() => token && updateRoutine(routine, token).catch((err) => setError(err.message))} placeholder="Scene trigger" className={INPUT_CLASS}/><input value={routine.schedule} onChange={(e) => setRoutines((rows) => rows.map((row) => row.id === routine.id ? {...row, schedule: e.target.value} : row))} onBlur={() => token && updateRoutine(routine, token).catch((err) => setError(err.message))} placeholder="e.g. 07:30 weekdays" className={INPUT_CLASS}/><input value={routine.condition} onChange={(e) => setRoutines((rows) => rows.map((row) => row.id === routine.id ? {...row, condition: e.target.value} : row))} onBlur={() => token && updateRoutine(routine, token).catch((err) => setError(err.message))} placeholder="Condition" className={INPUT_CLASS}/><button onClick={() => token && runRoutine(routine.id, token).then((result) => toast(result.results.join(" "), "success")).catch((err) => setError(err.message))} className={BUTTON_CLASS}>Test</button></div>)}</div></section>
        )}

        {activeTab === "automation" && (
        <section className="surface-card p-5 space-y-3">
          <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Scene editor</h2>
          <p className="text-[10px] text-zinc-500">Build an instant, deterministic routine. Test it from here before using the trigger with Jarvis.</p>
          <div className="grid gap-2 sm:grid-cols-2"><input value={sceneName} onChange={(e) => setSceneName(e.target.value)} placeholder="Scene name" className={INPUT_CLASS}/><input value={sceneTrigger} onChange={(e) => setSceneTrigger(e.target.value)} placeholder="Say this phrase" className={INPUT_CLASS}/><input value={sceneLightTarget} onChange={(e) => setSceneLightTarget(e.target.value)} placeholder="Light filter (blank = all)" className={INPUT_CLASS}/><select value={sceneLightAction} onChange={(e) => setSceneLightAction(e.target.value as "on" | "off")} className={INPUT_CLASS}><option value="on">Turn lights on</option><option value="off">Turn lights off</option></select>{sceneLightAction === "on" && <><input value={sceneBrightness} onChange={(e) => setSceneBrightness(e.target.value)} type="number" min="1" max="100" placeholder="Brightness %" className={INPUT_CLASS}/><input value={sceneColor} onChange={(e) => setSceneColor(e.target.value)} placeholder="RGB color, e.g. 0,120,255" className={INPUT_CLASS}/></>}<input value={sceneSpotify} onChange={(e) => setSceneSpotify(e.target.value)} placeholder="Spotify search (optional)" className={INPUT_CLASS}/><select value={sceneApp} onChange={(e) => setSceneApp(e.target.value)} className={INPUT_CLASS}><option value="">Do not launch an app</option><option value="steam">Launch Steam</option><option value="discord">Launch Discord</option><option value="spotify">Launch Spotify</option></select></div>
          <button onClick={handleCreateScene} disabled={sceneBusy || !sceneName.trim() || !sceneTrigger.trim()} className={BUTTON_CLASS}>{sceneBusy ? "Saving…" : "Save scene"}</button>
          <div className="space-y-2">{scenes.length === 0 ? <p className="text-[10px] text-zinc-600">No multi-action scenes yet.</p> : scenes.map((scene) => <div key={scene.id} className="flex items-center gap-3 rounded-lg border border-line px-3 py-2.5"><div className="min-w-0 flex-1"><p className="text-xs text-zinc-100">{scene.name}</p><p className="mt-1 truncate text-[10px] text-zinc-500">Say “{scene.trigger}” · {scene.actions.map((action) => action.kind).join(" + ")}</p></div><button onClick={() => token && runScene(scene.id, token).then((result) => toast(result.results.join(" "), "success")).catch((e) => setError(e.message))} className={BUTTON_CLASS}>Test</button><button onClick={() => token && deleteScene(scene.id, token).then(() => listScenes(token).then(setScenes)).catch((e) => setError(e.message))} className={BUTTON_CLASS}>Delete</button></div>)}</div>
        </section>
        )}

        {activeTab === "automation" && (
        <section className="surface-card p-5 space-y-3">
          <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Move personal setup</h2>
          <p className="text-[10px] text-zinc-500">Export scenes and non-secret settings for another Jarvis PC. Credentials, passwords, and device tokens are always excluded; importing leaves existing same-name scenes unchanged.</p>
          <div className="flex flex-wrap gap-2"><button onClick={handleExportSetup} className={BUTTON_CLASS}>Export setup</button><button onClick={() => importRef.current?.click()} className={BUTTON_CLASS}>Import setup</button><input ref={importRef} type="file" accept="application/json,.json" className="hidden" onChange={(e) => void handleImportSetup(e.target.files?.[0])} /></div>
        </section>
        )}

        {activeTab === "automation" && (
        <section className="surface-card p-5 space-y-3">
          <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Custom phrases</h2>
          <p className="text-[10px] text-zinc-500">
            An exact phrase — typed or, after &quot;hey jarvis&quot;, spoken — that skips the AI
            entirely and switches lights/switches instantly (Home Assistant). E.g. &quot;daddy&apos;s
            home&quot; → on, filtered to &quot;govee&quot;. Leave the filter blank to control every
            light and switch. Scenes can also set brightness, RGB color, and a Spotify search in one instant action.
          </p>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-[2fr_1fr_1fr_1fr_auto]">
            <input
              type="text"
              placeholder="Phrase, e.g. daddy's home"
              value={newPhrase}
              onChange={(e) => setNewPhrase(e.target.value)}
              className={INPUT_CLASS}
            />
            <input
              type="number"
              min="1"
              max="100"
              placeholder="Brightness % (optional)"
              value={newPhraseBrightness}
              onChange={(e) => setNewPhraseBrightness(e.target.value)}
              className={INPUT_CLASS}
            />
            <input
              type="text"
              placeholder="RGB, e.g. 0,120,255"
              value={newPhraseColor}
              onChange={(e) => setNewPhraseColor(e.target.value)}
              className={INPUT_CLASS}
            />
            <select
              value={newPhraseAction}
              onChange={(e) => setNewPhraseAction(e.target.value as "on" | "off" | "toggle" | "none")}
              className={INPUT_CLASS}
            >
              <option value="on" className="bg-zinc-900">on</option>
              <option value="off" className="bg-zinc-900">off</option>
              <option value="toggle" className="bg-zinc-900">toggle</option>
              <option value="none" className="bg-zinc-900">no light action</option>
            </select>
            <input
              type="text"
              placeholder="Device filter (optional, e.g. govee)"
              value={newPhraseFilter}
              onChange={(e) => setNewPhraseFilter(e.target.value)}
              className={INPUT_CLASS}
            />
            <input
              type="text"
              placeholder="Spotify search (optional)"
              value={newPhraseSpotify}
              onChange={(e) => setNewPhraseSpotify(e.target.value)}
              className={INPUT_CLASS}
            />
            <button
              onClick={handleCreatePhrase}
              disabled={creatingPhrase || !newPhrase.trim()}
              className={BUTTON_CLASS}
            >
              {creatingPhrase ? "Adding..." : "Add"}
            </button>
          </div>
          <div className="space-y-2">
            {phrases.length === 0 ? (
              <p className="text-[10px] text-zinc-600">No custom phrases yet.</p>
            ) : (
              phrases.map((p) => (
                <div
                  key={p.id}
                  className="flex items-center justify-between gap-3 border border-line rounded-lg px-3 py-2.5"
                >
                  <span className="text-xs text-zinc-100 min-w-0">
                    &quot;{p.phrase}&quot;
                    <span className="text-[10px] text-zinc-600 block truncate">
                      {p.action}
                      {p.device_filter && ` — matching "${p.device_filter}"`}
                      {p.brightness_pct && ` · ${p.brightness_pct}%`}
                      {p.rgb_color && ` · RGB ${p.rgb_color}`}
                      {p.spotify_query && " · Spotify"}
                    </span>
                  </span>
                  <button onClick={() => handleDeletePhrase(p.id)} className={`${BUTTON_CLASS} shrink-0`}>
                    Delete
                  </button>
                </div>
              ))
            )}
          </div>
        </section>
        )}

        {/* Security log (Milestone J) */}
        {activeTab === "security" && (
        <section className="surface-card p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Security log</h2>
            <button
              onClick={() => token && getAuditLog(token).then(setAudit).catch(() => {})}
              className="text-[10px] text-zinc-500 hover:text-zinc-200 uppercase tracking-wider transition-colors cursor-pointer"
            >
              refresh
            </button>
          </div>
          <p className="text-[10px] text-zinc-500">Recent tool calls — most recent first.</p>
          <div className="space-y-1">
            {audit.length === 0 ? (
              <p className="text-[10px] text-zinc-600">No tool calls recorded yet.</p>
            ) : (
              audit.map((a) => (
                <div
                  key={a.id}
                  className="flex items-center gap-2 border border-line rounded-lg px-3 py-2 text-[11px]"
                >
                  <span
                    className={`uppercase tracking-wider ${
                      a.status === "ran"
                        ? "text-zinc-200"
                        : a.status === "denied"
                          ? "text-amber-300"
                          : "text-red-300"
                    }`}
                  >
                    {a.status}
                  </span>
                  <span className="text-zinc-100">{a.tool}</span>
                  <span className="text-zinc-600">· {a.origin}</span>
                  {a.detail && <span className="text-zinc-500 truncate">— {a.detail}</span>}
                  <span className="ml-auto shrink-0 text-zinc-700">{a.created_at}</span>
                </div>
              ))
            )}
          </div>
        </section>
        )}

        {activeTab === "system" && (
        <section className="surface-card p-5 space-y-3">
          <div className="flex items-center justify-between"><h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// Voice + room performance</h2><button onClick={() => token && getPerformanceMetrics(token).then(setPerformanceMetrics).catch(() => {})} className="text-[10px] uppercase tracking-wider text-zinc-500 hover:text-zinc-200">refresh</button></div>
          <p className="text-[10px] text-zinc-500">Rolling measurements from this running Jarvis instance. Model timings are shown below.</p>
          <div className="grid gap-2 sm:grid-cols-3">{[["stt", "Speech to text"], ["tts", "Text to speech"], ["home_assistant", "Home Assistant"]].map(([key, label]) => { const item = performanceMetrics?.stages[key]; return <div key={key} className="rounded-lg border border-line p-3"><p className="text-xs text-zinc-300">{label}</p>{item ? <><p className="mt-2 text-lg text-cyan-300">{item.last_ms} ms</p><p className="text-[10px] text-zinc-500">avg {item.avg_ms} · p95 {item.p95_ms} · {item.calls} calls</p></> : <p className="mt-2 text-xs text-zinc-600">Waiting for first use</p>}</div>; })}</div>
        </section>
        )}

        {/* LLM metrics (Milestone AO) */}
        {activeTab === "system" && (
        <section className="surface-card p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-[10px] text-zinc-500 uppercase tracking-[0.25em]">// LLM metrics</h2>
            <button
              onClick={() => token && getLlmMetrics(token).then(setLlmMetrics).catch(() => {})}
              className="text-[10px] text-zinc-500 hover:text-zinc-200 uppercase tracking-wider transition-colors cursor-pointer"
            >
              refresh
            </button>
          </div>
          <p className="text-[10px] text-zinc-500">
            Latency and token usage per completion — last {llmMetrics?.window_hours ?? 24}h aggregates,
            then recent calls.
          </p>
          {!llmMetrics || llmMetrics.recent.length === 0 ? (
            <p className="text-[10px] text-zinc-600">No completions recorded yet.</p>
          ) : (
            <div className="space-y-3">
              <div className="text-[10px] text-zinc-500">
                Tokens (24h): {llmMetrics.tokens.prompt.toLocaleString()} prompt +{" "}
                {llmMetrics.tokens.completion.toLocaleString()} completion ={" "}
                <span className="text-zinc-300">{llmMetrics.tokens.total.toLocaleString()}</span>
              </div>
              <div className="space-y-1">
                {Object.entries(llmMetrics.contexts).map(([ctx, s]) => (
                  <div
                    key={ctx}
                    className="flex items-center gap-2 border border-line rounded-lg px-3 py-2 text-[11px]"
                  >
                    <span className="text-zinc-100 uppercase tracking-wider">{ctx}</span>
                    <span className="text-zinc-600">· {s.calls} calls</span>
                    <span className="text-zinc-500">avg {s.avg_latency_ms}ms</span>
                    <span className="text-zinc-500">p95 {s.p95_latency_ms}ms</span>
                    {s.retries > 0 && <span className="text-amber-300">{s.retries} retried</span>}
                  </div>
                ))}
              </div>
              <div className="space-y-1">
                {llmMetrics.recent.slice(0, 12).map((r) => (
                  <div
                    key={r.id}
                    className="flex items-center gap-2 border border-line rounded-lg px-3 py-2 text-[11px]"
                  >
                    <span className="text-zinc-100 uppercase tracking-wider">{r.context}</span>
                    <span className="text-zinc-500">{r.latency_ms}ms</span>
                    {r.prompt_tokens != null && (
                      <span className="text-zinc-600">
                        {r.prompt_tokens}+{r.completion_tokens ?? 0} tok
                      </span>
                    )}
                    {r.retried > 0 && <span className="text-amber-300">retried</span>}
                    <span className="ml-auto shrink-0 text-zinc-700">{r.created_at}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>
        )}
      </div>

      {pendingCount > 0 && (
        <div className="fixed inset-x-0 bottom-0 z-20 border-t border-line bg-zinc-950/95 backdrop-blur sm:left-[240px]">
          <div className="mx-auto flex max-w-3xl items-center justify-between gap-3 px-4 py-3">
            <span className="text-xs text-zinc-300">
              {pendingCount} unsaved change{pendingCount > 1 ? "s" : ""}
            </span>
            <span className="flex items-center gap-3">
              <button
                onClick={() => setEdited({})}
                className="text-[10px] text-zinc-500 hover:text-zinc-200 uppercase tracking-wider transition-colors cursor-pointer"
              >
                Discard
              </button>
              <button onClick={handleSaveAll} disabled={saving} className={BUTTON_CLASS}>
                {saving ? "Saving..." : "Save changes"}
              </button>
            </span>
          </div>
        </div>
      )}
    </main>
    </div>
  );
}
