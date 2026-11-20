"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { apiBase, approveAction, ChatResponse, controlRoomLight, createPhrase, getChatHistory, getHealth, getRoomLights, getRoomStatus, getSetupStatus, getSkills, HealthInfo, HistoryMessage, JarvisEvent, RoomLight, RoomSensor, setRoomLightBrightness, SetupStatus, SkillInfo, stopLocalVoice, StreamEvent, streamEdit, streamMessage, streamRetry, switchBranch, sendMessageWithImage, synthesizeSpeech, transcribeAudio } from "@/lib/api";
import { addActivityItem, addRunningTask } from "@/lib/activity";
import { SpeakQueue } from "@/lib/speakQueue";
import { startDeviceSocket, type DeviceSocket } from "@/lib/deviceSocket";
import { type PanelId } from "@/lib/panelLayout";
import { annotateFromServer, hasImageMarker, parseInterrupted, siblingNav } from "@/lib/messages";
import { firstImage, shouldSubmitComposer } from "@/lib/composer";
import { completeCommand, filterCommands, helpText, matchBuiltin, mergeCommands, slashQuery } from "@/lib/slashCommands";
import JarvisOrb from "@/app/components/JarvisOrb";
import Sidebar from "@/app/components/Sidebar";
import MessageContent, { CopyButton } from "@/app/components/MessageContent";
import ActivityCenter from "@/app/components/ActivityCenter";
import WorkspacePanels, { WorkspaceArea, type WorkspaceDots } from "@/app/components/WorkspacePanels";
import ScheduledCenter from "@/app/components/ScheduledCenter";
import HelpModal from "@/app/components/HelpModal";
import { useShellSurfaces } from "@/app/components/useShellSurfaces";
import { useToast } from "@/app/components/ToastProvider";

const DEVICE_RECONNECT_MS = 5000;
const DEFAULT_IMAGE_PROMPT = "What's in this image?";

// Shown calmly instead of a scary "backend down" when a request can't reach the
// server — the device socket auto-reconnects, so it usually is a blip.
const CONN_ERROR = "Couldn't reach Jarvis just now — it may be reconnecting. Give it a moment and try again.";

// Empty-state prompt chips: teach a brand-new user what to even say. Chosen to
// work without any integration configured (reminders, weather, tasks, timers,
// web, and a meta "what can you do").
const SUGGESTIONS = [
  "What can you help me with?",
  "Remind me to take a break in 30 minutes",
  "What's the weather today?",
  "Add 'try Jarvis voice' to my tasks",
  "Set a 5 minute timer",
  "Search the web for today's news",
];

// Milestone BG — id/siblings arrive from server history (annotateFromServer
// pairs them onto streamed bubbles after a turn settles) and unlock the
// retry/edit/branch controls; interrupted marks a reply the user stopped.
type Message = {
  role: "user" | "jarvis";
  text: string;
  time: number;
  tools?: string[];
  // Streamed turns carry per-call action summaries (e.g. "Write to file: …")
  // keyed by position, matching tools; history reloads only have the names.
  toolDetails?: (string | undefined)[];
  imageUrl?: string;
  id?: number;
  siblings?: number[];
  interrupted?: boolean;
};

function toMessage(m: HistoryMessage): Message {
  const { text, interrupted } = parseInterrupted(m.content);
  return {
    role: m.role === "user" ? "user" : "jarvis",
    text,
    // SQLite CURRENT_TIMESTAMP is UTC without a zone suffix.
    time: Date.parse(m.created_at.replace(" ", "T") + "Z"),
    id: m.id,
    siblings: m.siblings,
    interrupted: interrupted || undefined,
    // Optional-chained: a pre-tool-call-visibility backend (older running
    // instance) omits tools_used entirely — same version-skew hazard as
    // SetupStatus, so this must degrade instead of crashing on m.tools_used.length.
    tools: m.tools_used?.length ? m.tools_used : undefined,
  };
}
// via: which channel the approval arrived on, and therefore where the answer
// goes — "device" answers over the /device socket, "http" via POST /chat/approve.
type PendingApproval = { id: string; description: string; via: "http" | "device" };
type VoiceState = "idle" | "listening" | "awake" | "processing" | "disconnected";

const VOICE_STATE_LABEL: Record<VoiceState, string> = {
  idle: "Voice console idle",
  listening: "Listening for \"hey jarvis\"...",
  awake: "Listening...",
  processing: "Thinking...",
  disconnected: "Disconnected",
};

const VOICE_DOT_CLASS: Record<VoiceState, string> = {
  idle: "bg-gray-600",
  listening: "bg-cyan-400 voice-dot-listening",
  awake: "bg-amber-400 voice-dot-awake",
  processing: "bg-cyan-300 voice-dot-awake",
  disconnected: "bg-red-500",
};

function formatTime(ms: number): string {
  return new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function MicIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="w-4 h-4">
      <rect x="9" y="2" width="6" height="12" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0" strokeLinecap="round" />
      <path d="M12 18v3M9 21h6" strokeLinecap="round" />
    </svg>
  );
}

function EarIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="w-4 h-4">
      <path
        d="M8 16c-2.5-1-4-3.3-4-6a8 8 0 1 1 14 5.2c-.8.9-1.2 1.5-1.2 2.8a2.5 2.5 0 0 1-5 0v-1"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path d="M10 9.5a2 2 0 1 1 4 0c0 1.2-.7 1.7-1.4 2.3-.4.4-.6.8-.6 1.2" strokeLinecap="round" />
    </svg>
  );
}

function SendIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="w-4 h-4">
      <path d="M4 12 20 4l-7 16-2.5-6.5L4 12Z" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

function StopIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className="h-3.5 w-3.5">
      <rect x="6" y="6" width="12" height="12" rx="2" />
    </svg>
  );
}

function ImageIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="w-4 h-4">
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <circle cx="8.5" cy="9.5" r="1.5" />
      <path d="M21 16l-5-5-4 4-2-2-5 5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function ChevronIcon({ open }: { open: boolean }) {
  return (
    <svg
      viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      className={`h-3 w-3 shrink-0 transition-transform ${open ? "rotate-180" : ""}`}
      aria-hidden="true"
    >
      <path d="M6 9l6 6 6-6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function WrenchIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="h-3 w-3 shrink-0" aria-hidden="true">
      <path
        d="M14.7 6.3a4 4 0 0 0-5.4 5.4L4 17a2.1 2.1 0 0 0 3 3l5.3-5.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-2.4 2.6-2.6z"
        strokeLinecap="round" strokeLinejoin="round"
      />
    </svg>
  );
}

// Tool-call trace attached to a reply: collapsed to a count chip by default,
// expanding inline (above the bubble, pushing content down — not a popover)
// into a numbered per-call list. Each row shows the call's one-line action
// summary (first line of its _rich_detail); clicking a row opens the full
// detail in a scrollable monospace panel. Grows live during streaming
// (runTurn updates msg.tools on every "tool" event) and survives reload via
// the server's persisted tools_used column. details is index-aligned with
// tools and only populated for the live session — a reloaded history entry
// only has names.
function ToolCallsBadge({ tools, details }: { tools: string[]; details?: (string | undefined)[] }) {
  const [open, setOpen] = useState(false);
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  const toggleExpanded = (j: number) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(j)) next.delete(j); else next.add(j);
      return next;
    });
  return (
    // w-[32rem] only matters while open: it widens the message column up to
    // its own max-width cap; max-w-full then clamps the panel back to the
    // resolved column width so nothing overflows on narrow screens.
    <div className={`mb-1 ${open ? "w-[32rem] max-w-full" : ""}`}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className={`flex items-center gap-1.5 rounded-md border px-2 py-1 font-hudmono text-[10px] uppercase tracking-wider transition-colors ${
          open
            ? "border-cyan-800/60 bg-zinc-900 text-cyan-400"
            : "border-line bg-zinc-900 text-zinc-500 hover:border-cyan-800/60 hover:text-cyan-400"
        }`}
      >
        <WrenchIcon />
        Activity · {tools.length} completed step{tools.length === 1 ? "" : "s"}
        <ChevronIcon open={open} />
      </button>
      {open && (
        <div className="mt-1 overflow-hidden rounded-lg border border-line bg-surface">
          {tools.map((tool, j) => {
            const detail = details?.[j];
            // First line of the rich detail = the backend's one-line action
            // description — the row's primary text (Claude Code-style; the
            // tool name demotes to a tag). Below it in the payload: the exact
            // call signature, then any content body. History reloads have no
            // detail, so the name is the fallback primary.
            const summary = detail?.split("\n", 1)[0];
            const isOpen = expanded.has(j);
            return (
              <div key={j} className={j > 0 ? "border-t border-line/60" : ""}>
                <button
                  type="button"
                  onClick={() => detail && toggleExpanded(j)}
                  disabled={!detail}
                  aria-expanded={detail ? isOpen : undefined}
                  className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left font-hudmono text-[11px] transition-colors enabled:hover:bg-zinc-900/60 disabled:cursor-default"
                >
                  <span className="shrink-0 text-[10px] text-cyan-600/80">
                    {String(j + 1).padStart(2, "0")}
                  </span>
                  <span className="min-w-0 flex-1 truncate text-zinc-300">{summary ?? tool}</span>
                  {summary && (
                    <span className="shrink-0 rounded bg-zinc-900 px-1 py-px text-[9px] uppercase tracking-wider text-zinc-600">
                      {tool}
                    </span>
                  )}
                  <span className="shrink-0 text-emerald-500">✓</span>
                  {detail && <span className="text-zinc-600"><ChevronIcon open={isOpen} /></span>}
                </button>
                {isOpen && detail && (
                  <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-words border-t border-line/60 bg-black/40 px-3 py-2 font-hudmono text-[11px] leading-relaxed text-zinc-400">
                    {detail}
                  </pre>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

export default function ChatPage() {
  const { toast } = useToast();
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  // A local Ollama round can take minutes on CPU; without this, a newcomer
  // watching "Thinking..." past ~15s has no way to tell slow from hung.
  const [slowThinking, setSlowThinking] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);
  const historyRequestRef = useRef(0);
  const [token, setToken] = useState<string | null>(null);
  // Milestone BA — the active thread survives reloads; null falls back to the
  // backend's default "main" session, so pre-BA behavior is unchanged until
  // the Recent list is actually used. (Guarded: the static export prerenders
  // this component once at build time, where localStorage doesn't exist.)
  const [sessionId, setSessionId] = useState<string | null>(() =>
    typeof window === "undefined" ? null : localStorage.getItem("session")
  );
  const [pendingApproval, setPendingApproval] = useState<PendingApproval | null>(null);
  const [recording, setRecording] = useState(false);
  const [alwaysListening, setAlwaysListening] = useState(false);
  const [voiceState, setVoiceState] = useState<VoiceState>("idle");
  const [attachedImage, setAttachedImage] = useState<File | null>(null);
  const [composerDragActive, setComposerDragActive] = useState(false);
  const [orbAnalyser, setOrbAnalyser] = useState<AnalyserNode | null>(null);
  // Milestone Y — active countdown timers (from timer_set/timer_done/timer_cancelled events)
  const [timers, setTimers] = useState<{ id: number; label: string; endsAt: string }[]>([]);
  // Milestone AQ — "update available" banner, fed by /health's update object
  const [update, setUpdate] = useState<HealthInfo["update"] | null>(null);
  const [updateDismissed, setUpdateDismissed] = useState(false);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [roomLights, setRoomLights] = useState<RoomLight[]>([]);
  const [roomSensors, setRoomSensors] = useState<RoomSensor[]>([]);
  const [roomLoading, setRoomLoading] = useState(false);
  const [roomError, setRoomError] = useState<string | null>(null);
  const [roomBusy, setRoomBusy] = useState<string | null>(null);
  const [roomExpanded, setRoomExpanded] = useState(() => typeof window === "undefined" || localStorage.getItem("room-controls-expanded") !== "false");
  const [commandPaletteOpen, setCommandPaletteOpen] = useState(false);
  const [commandPaletteQuery, setCommandPaletteQuery] = useState("");
  const [commandPaletteIndex, setCommandPaletteIndex] = useState(0);
  const [roomSetupOpen, setRoomSetupOpen] = useState(false);
  const [scenePhrase, setScenePhrase] = useState("gaming mode");
  const [sceneAction, setSceneAction] = useState<"on" | "off">("on");
  const [sceneTarget, setSceneTarget] = useState("");
  const [sceneSaving, setSceneSaving] = useState(false);
  const [sceneSaved, setSceneSaved] = useState(false);
  const [turnStartedAt, setTurnStartedAt] = useState<number | null>(null);
  const [turnElapsed, setTurnElapsed] = useState(0);
  // Device-socket connection state — drives the calm "connecting" banner.
  const [connected, setConnected] = useState(false);
  // Milestone BE — deleting the active thread leaves it for a fresh session
  // right away; if the delete is undone the conversation is still in Recent.
  const handleSessionDeleted = useCallback((id: string) => {
    if (id !== sessionId) return;
    historyRequestRef.current += 1;
    setHistoryLoading(false);
    turnSeqRef.current += 1;
    setSessionId(crypto.randomUUID());
    setMessages([]);
  }, [sessionId]);
  // Milestone BD — sidebar status surfaces (sessions/activity/scheduled) and
  // their drawers live in the shared shell hook so Settings renders them too.
  const {
    sessions, refreshSessions,
    handleRenameSession, handleDeleteSession, handleSearchSessions,
    activityOpen, activityState, setActivityState, openActivity, closeActivity, refreshActivity, handleDismissActivity,
    scheduledOpen, scheduledState, openScheduled, closeScheduled, refreshScheduled,
    handleCancelReminder, handleToggleSchedule, handleDeleteSchedule, enableNotifications,
  } = useShellSurfaces(token, handleSessionDeleted);
  const [activeTool, setActiveTool] = useState<{ name: string; detail?: string } | null>(null);
  // Milestone BH — workspace-panel activity dots, set when matching tools run
  // and cleared when the panel opens.
  const [wsDots, setWsDots] = useState<WorkspaceDots>({ terminal: false, browser: false, diff: false });
  // Milestone BM — terminal and browser are independent panels; each can be
  // open in its own zone (right or bottom edge, owned by WorkspaceArea).
  const [openPanels, setOpenPanels] = useState<Record<PanelId, boolean>>({ terminal: false, browser: false });
  const togglePanel = (id: PanelId) => {
    setWsDots((d) => ({ ...d, [id]: false }));
    setOpenPanels((current) => ({ ...current, [id]: !current[id] }));
  };
  const closePanel = (id: PanelId) => setOpenPanels((current) => ({ ...current, [id]: false }));
  const flagWorkspaceTool = (name: string) =>
    setWsDots((d) => {
      if (name === "run_shell") return { ...d, terminal: true };
      if (name.startsWith("browser_")) return { ...d, browser: true };
      if (name === "write_file") return { ...d, diff: true };
      return d;
    });
  const [turnStopped, setTurnStopped] = useState(false);
  const [showHelp, setShowHelp] = useState(false);
  // Setup status — drives the no-brain banner, voice guards, and help-panel
  // "needs setup" tags. Null while loading/unreachable = no warnings shown.
  const [setupStatus, setSetupStatus] = useState<SetupStatus | null>(null);
  // Milestone AU — type-ahead queue: messages typed while a reply streams (or
  // an approval is pending) wait here and auto-send in order. Per-tab, in-memory.
  const [queuedMsgs, setQueuedMsgs] = useState<string[]>([]);
  // Milestone AU — aborts the in-flight stream (the stop button). Only set for
  // streaming text turns; image sends aren't stoppable.
  const abortRef = useRef<AbortController | null>(null);
  const speakQueueRef = useRef<SpeakQueue | null>(null);
  const playingAudioRef = useRef<HTMLAudioElement | null>(null);
  // Milestone BG — bumped whenever the transcript changes hands (new turn,
  // session switch, branch switch); an in-flight history sync from an older
  // sequence throws its result away instead of annotating the wrong transcript.
  const turnSeqRef = useRef(0);
  // Milestone BG — inline edit-and-resend state for one user message.
  const [editing, setEditing] = useState<{ index: number; id: number; text: string } | null>(null);
  // Milestone AW — slash commands: skills for the popup (fetched on first "/"),
  // the highlighted row, and whether Esc dismissed the menu for this input.
  const [slashSkills, setSlashSkills] = useState<SkillInfo[]>([]);
  const [slashIndex, setSlashIndex] = useState(0);
  const [slashDismissed, setSlashDismissed] = useState(false);
  const slashFetchedRef = useRef(false);

  const attachedImagePreviewUrl = useMemo(
    () => (attachedImage ? URL.createObjectURL(attachedImage) : null),
    [attachedImage]
  );
  useEffect(() => {
    return () => {
      if (attachedImagePreviewUrl) URL.revokeObjectURL(attachedImagePreviewUrl);
    };
  }, [attachedImagePreviewUrl]);

  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const composerDragDepthRef = useRef(0);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const deviceRef = useRef<DeviceSocket | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const micStreamRef = useRef<MediaStream | null>(null);
  // Ref mirror of alwaysListening — the device socket effect runs once per
  // token, so its onmessage closure would otherwise see a stale value.
  const alwaysListeningRef = useRef(false);
  const connectedOnceRef = useRef(false);
  const router = useRouter();

  useEffect(() => {
    const textarea = inputRef.current;
    if (!textarea) return;
    textarea.style.height = "auto";
    const height = Math.min(textarea.scrollHeight, 144);
    textarea.style.height = `${height}px`;
    textarea.style.overflowY = textarea.scrollHeight > 144 ? "auto" : "hidden";
  }, [input]);

  useEffect(() => {
    if (sessionId) localStorage.setItem("session", sessionId);
  }, [sessionId]);

  // Keep the current conversation visible until the latest selection loads.
  const switchSession = useCallback(async (id: string) => {
    if (!token || loading || pendingApproval || recording) return;
    const request = ++historyRequestRef.current;
    setHistoryLoading(true);
    try {
      const hist = await getChatHistory(token, 50, id);
      if (request !== historyRequestRef.current) return;
      turnSeqRef.current += 1;
      setEditing(null);
      setSessionId(id);
      setMessages(hist.map(toMessage));
    } catch {
      if (request === historyRequestRef.current) toast("Failed to load conversation", "error");
    } finally {
      if (request === historyRequestRef.current) setHistoryLoading(false);
    }
  }, [token, loading, pendingApproval, recording, toast]);

  // The server saves a new chat when its first message arrives.
  const newChat = useCallback(() => {
    if (loading || pendingApproval || recording) return;
    historyRequestRef.current += 1;
    setHistoryLoading(false);
    turnSeqRef.current += 1;
    setEditing(null);
    setSessionId(crypto.randomUUID());
    setMessages([]);
  }, [loading, pendingApproval, recording]);

  useEffect(() => {
    const t = localStorage.getItem("token");
    if (!t) { router.replace("/login"); return; }
    setToken(t);
  }, [router]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  useEffect(() => {
    if (!token) return;
    getHealth().then((h) => { setHealth(h); setUpdate(h.update ?? null); }).catch(() => {});
    getSetupStatus(token).then(setSetupStatus).catch(() => {});
  }, [token]);

  const refreshRoomLights = useCallback(async () => {
    if (!token || !setupStatus?.homeassistant.configured) return;
    setRoomLoading(true);
    try {
      const [room, status] = await Promise.all([getRoomLights(token), getRoomStatus(token)]);
      setRoomLights(room.lights);
      setRoomSensors(status.sensors);
      setRoomError(null);
    } catch {
      setRoomError("Jarvis could not reach Home Assistant. Check its URL, token, and whether it is online.");
    } finally {
      setRoomLoading(false);
    }
  }, [token, setupStatus?.homeassistant.configured]);

  useEffect(() => {
    void refreshRoomLights();
    if (!setupStatus?.homeassistant.configured) return;
    const interval = window.setInterval(() => void refreshRoomLights(), 10_000);
    return () => window.clearInterval(interval);
  }, [refreshRoomLights, setupStatus?.homeassistant.configured]);

  useEffect(() => {
    if (turnStartedAt === null) return;
    setTurnElapsed(Date.now() - turnStartedAt);
    const interval = window.setInterval(() => setTurnElapsed(Date.now() - turnStartedAt), 250);
    return () => window.clearInterval(interval);
  }, [turnStartedAt]);

  useEffect(() => {
    localStorage.setItem("room-controls-expanded", String(roomExpanded));
  }, [roomExpanded]);

  // The ambient PC voice loop reports detailed, short-lived stages (STT,
  // thinking, TTS, speaking) through setup status. Poll while this page is
  // open so the dorm dashboard shows what is actually delaying a voice turn.
  useEffect(() => {
    if (!token) return;
    const refreshVoicePipeline = () => getSetupStatus(token).then(setSetupStatus).catch(() => {});
    const interval = window.setInterval(refreshVoicePipeline, 1500);
    return () => window.clearInterval(interval);
  }, [token]);

  // Hydrate the transcript from server-side history so navigating to Settings
  // (or a refresh) doesn't blank the chat. Ref-guarded against StrictMode's
  // double effect run; prepended so anything that already arrived stays.
  const historyLoadedRef = useRef(false);
  useEffect(() => {
    if (!token || historyLoadedRef.current) return;
    historyLoadedRef.current = true;
    const seq = turnSeqRef.current;
    getChatHistory(token, 50, sessionId)
      .then((hist) => {
        if (seq !== turnSeqRef.current) return;
        const restored: Message[] = hist.map(toMessage);
        if (restored.length > 0) setMessages((prev) => [...restored, ...prev]);
      })
      .catch(() => {});
    // sessionId is stable here — set once from localStorage before this runs.
  }, [token, sessionId]);

  // Same "is the brain usable" predicate as the Settings setup-health panel.
  const brainReady =
    setupStatus !== null &&
    (setupStatus.llm.provider === "ollama"
      ? setupStatus.ollama.reachable && setupStatus.ollama.chat_model_pulled
      : setupStatus.llm.credentials);

  // Guided first success — the setup wizard finishes to /?welcome=1 and we
  // auto-send one intro message, so a new user's first sight is Jarvis working.
  // The param is stripped immediately so a refresh doesn't re-send; if the
  // brain isn't ready the no-brain banner takes over instead.
  const welcomeHandledRef = useRef(false);
  useEffect(() => {
    if (!token || setupStatus === null || welcomeHandledRef.current) return;
    if (!new URLSearchParams(window.location.search).has("welcome")) return;
    welcomeHandledRef.current = true;
    window.history.replaceState(null, "", "/");
    if (brainReady) {
      sendUserMessage("Introduce yourself and tell me three things you can do.");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, setupStatus, brainReady]);

  useEffect(() => {
    if (!loading) {
      setSlowThinking(false);
      return;
    }
    const timer = setTimeout(() => setSlowThinking(true), 15000);
    return () => clearTimeout(timer);
  }, [loading]);

  useEffect(() => {
    if (!token) return;

    function handleEvent(event: JarvisEvent) {
      const notify = (title: string, body: string) => {
        if (typeof Notification !== "undefined" && Notification.permission === "granted") {
          new Notification(title, { body });
        }
      };
      if (event.type === "activity_created") {
        setActivityState((state) => addActivityItem(state, event.item));
      } else if (event.type === "task_started") {
        setActivityState((state) => addRunningTask(state, event.task));
      } else if (event.type === "reminder") {
        notify("Jarvis", event.message);
        void refreshScheduled();
        setMessages((prev) => [...prev, { role: "jarvis", text: event.message, time: Date.now() }]);
      } else if (event.type === "briefing") {
        notify("Jarvis — Daily Briefing", event.content.slice(0, 120));
        setMessages((prev) => [...prev, { role: "jarvis", text: event.content, time: Date.now() }]);
      } else if (event.type === "task_result") {
        void refreshActivity();
        notify("Jarvis — Task complete", event.goal.slice(0, 120));
        setMessages((prev) => [
          ...prev,
          { role: "jarvis", text: `Task complete: ${event.goal}\n\n${event.content}`, time: Date.now() },
        ]);
      } else if (event.type === "timer_set") {
        void refreshScheduled();
        setTimers((prev) => [
          ...prev.filter((t) => t.id !== event.id),
          { id: event.id, label: event.label, endsAt: event.ends_at },
        ]);
      } else if (event.type === "timer_done") {
        notify("Jarvis — Timer", event.message);
        void refreshScheduled();
        setTimers((prev) => prev.filter((t) => t.id !== event.id));
        setMessages((prev) => [...prev, { role: "jarvis", text: event.message, time: Date.now() }]);
      } else if (event.type === "timer_cancelled") {
        void refreshScheduled();
        setTimers((prev) => prev.filter((t) => t.id !== event.id));
      }
    }

    // Milestone K — the server streams TTS as several "speak" chunks per reply.
    // The queue machine (lib/speakQueue.ts, unit-tested) owns ordering and
    // playback_done timing; this wiring supplies the socket and audio callbacks.
    const speakQueue = new SpeakQueue(
      () => deviceRef.current?.send(JSON.stringify({ type: "playback_done" })),
      (blob, onEnded) => {
        let audioEl: HTMLAudioElement | null = null;
        playWavBlob(blob, onEnded, (a) => { audioEl = a; playingAudioRef.current = a; });
        return () => {
          const audio = audioEl;
          audioEl = null;
          if (audio) {
            audio.pause();
            // pause() never fires onended — run the same cleanup a natural end
            // would (revoke URL, drop the orb analyser, release the queue pump).
            audio.onended?.call(audio, new Event("ended"));
            audio.onended = null;
          }
          if (playingAudioRef.current === audio) playingAudioRef.current = null;
        };
      },
    );
    speakQueueRef.current = speakQueue;

    // Socket lifecycle (hello, dispatch, reconnect) lives in
    // lib/deviceSocket.ts, unit-tested; this wiring is React state only.
    const device = startDeviceSocket({
      url: `${apiBase().replace(/^http/, "ws")}/device?token=${token}`,
      capabilities: ["mic", "speaker", "display"],
      reconnectMs: DEVICE_RECONNECT_MS,
      handlers: {
        onOpen: () => {
          setConnected(true);
          void refreshActivity();
          void refreshScheduled();
          if (connectedOnceRef.current) toast("Connection restored", "success");
          connectedOnceRef.current = true;
        },
        onClose: () => {
          setConnected(false);
          speakQueue.reset();
          speakQueueRef.current = null;
        },
        onEvent: handleEvent,
        // The server sends state transitions whenever a mic is declared —
        // only reflect them in the HUD while the mic toggle is actually on.
        onState: (value) => {
          if (alwaysListeningRef.current) setVoiceState(value);
        },
        // Server-side voice loop: the backend pushes both sides of the exchange.
        onDisplay: (msg) => {
          setMessages((prev) => [
            ...prev,
            {
              role: msg.role === "user" ? "user" : "jarvis",
              text: msg.text,
              time: Date.now(),
              tools: msg.tools_used,
              imageUrl: msg.images?.length ? `data:image/png;base64,${msg.images[0]}` : undefined,
            },
          ]);
        },
        onSpeak: (audio) => speakQueue.push(audio),
        onSpeakDone: () => speakQueue.markDone(),
        onStopPlayback: () => speakQueue.stopPlayback(),
        onApproval: (id, description) => setPendingApproval({ id, description, via: "device" }),
        onError: (message) => {
          toast(message, "error");
          setMessages((prev) => [...prev, { role: "jarvis", text: message, time: Date.now() }]);
        },
      },
    });
    deviceRef.current = device;

    return () => {
      deviceRef.current = null;
      device.stop();
      speakQueueRef.current = null;
    };
  }, [token, refreshActivity, refreshScheduled, setActivityState, toast]);

  function handleChatResponse(res: ChatResponse) {
    setSessionId(res.session_id);
    res.tools_used?.forEach(flagWorkspaceTool);
    if (res.approval_id) {
      setPendingApproval({ id: res.approval_id, description: res.approval_description ?? "", via: "http" });
    } else {
      setMessages((prev) => [
        ...prev,
        {
          role: "jarvis",
          text: res.response,
          time: Date.now(),
          tools: res.tools_used,
          toolDetails: res.tool_details,
          imageUrl: res.images?.length ? `data:image/png;base64,${res.images[0]}` : undefined,
        },
      ]);
      void refreshSessions();
      void syncTranscript();
    }
  }

  // Milestone BG — after a turn settles, pull server history and annotate the
  // on-screen transcript with ids/siblings (never replacing it — screenshots
  // and error bubbles are client-only). The seq guard drops the result if the
  // transcript changed hands while the fetch was in flight.
  async function syncTranscript(delayMs = 0) {
    if (!token) return;
    const seq = turnSeqRef.current;
    if (delayMs) await new Promise((resolve) => setTimeout(resolve, delayMs));
    try {
      const hist = await getChatHistory(token, 50, sessionId);
      if (seq !== turnSeqRef.current) return;
      const server = hist.map(toMessage);
      setMessages((prev) => annotateFromServer(prev, server));
    } catch {
      // annotation is best-effort — the next settled turn tries again
    }
  }

  // Shared turn driver (Milestone BG): normal sends, retries, and edits differ
  // only in which stream they open and how the transcript is prepared.
  async function runTurn(
    makeStream: (signal: AbortSignal) => AsyncGenerator<StreamEvent>,
    optimistic: (prev: Message[]) => Message[],
    autoSpeak = false,
  ) {
    if (!token || historyLoading) return;
    turnSeqRef.current += 1;
    setEditing(null);
    const ac = new AbortController();
    abortRef.current = ac;
    setTurnStopped(false);
    setActiveTool(null);
    setMessages(optimistic);
    setLoading(true);
    setTurnStartedAt(Date.now());

    try {
      let fullText = "";
      let toolsUsed: string[] = [];
      let toolDetails: (string | undefined)[] = [];

      for await (const event of makeStream(ac.signal)) {
        if (event.type === "token") {
          fullText += event.text;
          setMessages((prev) => {
            const next = [...prev];
            next[next.length - 1] = { ...next[next.length - 1], text: fullText };
            return next;
          });
        } else if (event.type === "tool_start") {
          setActiveTool({ name: event.name, detail: event.detail });
        } else if (event.type === "tool") {
          setActiveTool((current) => current?.name === event.name ? null : current);
          flagWorkspaceTool(event.name);
          toolsUsed = [...toolsUsed, event.name];
          toolDetails = [...toolDetails, event.detail];
          // Grow the message's tool-call dropdown live, call by call, rather
          // than waiting for "done" — matches the running status pill above it.
          setMessages((prev) => {
            const next = [...prev];
            next[next.length - 1] = { ...next[next.length - 1], tools: toolsUsed, toolDetails };
            return next;
          });
        } else if (event.type === "approval") {
          setActiveTool(null);
          setMessages((prev) => prev.slice(0, -1));
          setPendingApproval({ id: event.id, description: event.description, via: "http" });
        } else if (event.type === "done") {
          setActiveTool(null);
          setSessionId(event.session_id);
          const doneImages = event.images;
          setMessages((prev) => {
            const next = [...prev];
            next[next.length - 1] = {
              ...next[next.length - 1],
              tools: event.tools_used,
              toolDetails,
              imageUrl: doneImages?.length ? `data:image/png;base64,${doneImages[0]}` : undefined,
            };
            return next;
          });
          if (autoSpeak && fullText) handleSpeak(fullText);
        } else if (event.type === "error") {
          setActiveTool(null);
          toast(event.message || "Jarvis hit an error", "error");
          // The server reached us fine — this is the actual failure (bad API
          // key, missing model, …). Masking it as a connection blip told stuck
          // users to wait for something waiting would never fix.
          const errText = event.message
            ? `Jarvis hit an error: ${event.message}\n\nIf this mentions an API key or model, check Settings → AI.`
            : CONN_ERROR;
          setMessages((prev) => {
            const next = [...prev];
            next[next.length - 1] = { ...next[next.length - 1], text: errText };
            return next;
          });
        }
      }
    } catch {
      // A deliberate stop isn't an error: the partial reply stays on screen
      // (the backend saved it to history marked "[interrupted]").
      if (!ac.signal.aborted) {
        toast(CONN_ERROR, "error");
        setMessages((prev) => {
          const next = [...prev];
          next[next.length - 1] = { ...next[next.length - 1], text: CONN_ERROR };
          return next;
        });
      } else {
        // Flag it locally right away — the badge shouldn't wait for the sync.
        setMessages((prev) => {
          const next = [...prev];
          const last = next[next.length - 1];
          if (last?.role === "jarvis" && last.text) next[next.length - 1] = { ...last, interrupted: true };
          return next;
        });
      }
    } finally {
      abortRef.current = null;
      setActiveTool(null);
      setLoading(false);
      setTurnStartedAt(null);
      inputRef.current?.focus();
      void refreshSessions();
      // The interrupted save is a detached server-side task — give it a beat.
      void syncTranscript(ac.signal.aborted ? 600 : 0);
    }
  }

  function sendUserMessage(text: string, autoSpeak = false) {
    if (!token) return;
    return runTurn(
      (signal) => streamMessage(text, sessionId, token, signal),
      (prev) => [
        ...prev,
        { role: "user", text, time: Date.now() },
        { role: "jarvis", text: "", time: Date.now() },
      ],
      autoSpeak,
    );
  }

  // Milestone BG — regenerate the reply at transcript index i as a sibling
  // branch; everything after the anchor leaves the screen (it lives on as the
  // abandoned branch, reachable with the ‹ › controls).
  function handleRetry(id: number, index: number) {
    if (!token || loading || pendingApproval) return;
    return runTurn(
      (signal) => streamRetry(id, token, signal),
      (prev) => [...prev.slice(0, index), { role: "jarvis", text: "", time: Date.now() }],
    );
  }

  // Milestone BG — edit-and-resend: the edited text forks the conversation at
  // that user message; the original branch survives server-side.
  function submitEdit() {
    if (!token || !editing || loading || pendingApproval) return;
    const { id, index } = editing;
    const text = editing.text.trim();
    if (!text) return;
    return runTurn(
      (signal) => streamEdit(id, text, token, signal),
      (prev) => [
        ...prev.slice(0, index),
        { role: "user", text, time: Date.now() },
        { role: "jarvis", text: "", time: Date.now() },
      ],
    );
  }

  // Milestone BG — jump to the branch containing the clicked sibling; the
  // server descends to that branch's newest tip and returns the new path.
  async function handleBranch(targetId: number) {
    if (!token || loading || historyLoading || pendingApproval || recording) return;
    const request = ++historyRequestRef.current;
    setHistoryLoading(true);
    try {
      const res = await switchBranch(targetId, token);
      if (request !== historyRequestRef.current) return;
      turnSeqRef.current += 1;
      setEditing(null);
      setMessages(res.messages.map(toMessage));
    } catch {
      if (request === historyRequestRef.current) toast("Couldn't switch branches", "error");
    } finally {
      if (request === historyRequestRef.current) setHistoryLoading(false);
    }
  }

  function handleStop() {
    setTurnStopped(true);
    abortRef.current?.abort();
    speakQueueRef.current?.stopPlayback();
    const audio = playingAudioRef.current;
    if (audio) {
      audio.pause();
      audio.onended?.call(audio, new Event("ended"));
      audio.onended = null;
      playingAudioRef.current = null;
    }
    if (token) void stopLocalVoice(token).catch(() => {});
  }

  async function toggleRoomLight(light: RoomLight) {
    if (!token || roomBusy || !light.available) return;
    const action = light.state === "on" ? "off" : "on";
    setRoomBusy(light.id);
    try {
      await controlRoomLight(light.id, action, token);
      setRoomLights((previous) => previous.map((item) =>
        item.id === light.id ? { ...item, state: action === "on" ? "on" : "off" } : item
      ));
      toast(`${light.name} turned ${action}`, "success");
    } catch (error) {
      toast(error instanceof Error ? error.message : "Could not control that light", "error");
    } finally {
      setRoomBusy(null);
    }
  }

  async function turnOffAllRoomLights() {
    if (!token || roomBusy) return;
    const active = roomLights.filter((light) => light.state === "on" && light.available);
    if (!active.length) return;
    setRoomBusy("all");
    try {
      for (const light of active) await controlRoomLight(light.id, "off", token);
      setRoomLights((previous) => previous.map((light) => active.some((item) => item.id === light.id) ? { ...light, state: "off" } : light));
      toast(`Turned off ${active.length} light${active.length === 1 ? "" : "s"}`, "success");
    } catch (error) {
      toast(error instanceof Error ? error.message : "Could not turn off all lights", "error");
      void refreshRoomLights();
    } finally {
      setRoomBusy(null);
    }
  }

  async function setLightBrightness(light: RoomLight, brightness: number) {
    if (!token || roomBusy || !light.available) return;
    setRoomBusy(light.id);
    try {
      await setRoomLightBrightness(light.id, brightness, token);
      setRoomLights((previous) => previous.map((item) => item.id === light.id ? { ...item, state: "on", brightness: Math.round(brightness * 255 / 100) } : item));
    } catch (error) {
      toast(error instanceof Error ? error.message : "Could not set brightness", "error");
    } finally {
      setRoomBusy(null);
    }
  }

  async function saveRoomScene() {
    if (!token || !scenePhrase.trim()) return;
    setSceneSaving(true);
    try {
      await createPhrase(scenePhrase, sceneAction, sceneTarget, "", token);
      setSceneSaved(true);
      toast(`Saved “${scenePhrase.trim()}”`, "success");
    } catch (error) {
      toast(error instanceof Error ? error.message : "Could not save scene", "error");
    } finally {
      setSceneSaving(false);
    }
  }

  function runPaletteCommand(command: "focus" | "gaming" | "listen" | "stop" | "settings") {
    setCommandPaletteOpen(false);
    if (command === "focus") {
      inputRef.current?.focus();
    } else if (command === "gaming") {
      void sendUserMessage("Jarvis, gaming mode please", true);
    } else if (command === "listen") {
      handleToggleAlwaysListening();
    } else if (command === "stop") {
      handleStop();
    } else {
      router.push("/settings");
    }
  }

  // Esc interrupts the in-flight reply, same as the stop button (a no-op when
  // nothing is streaming — image sends and idle states have no controller).
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCommandPaletteOpen((open) => !open);
        setCommandPaletteQuery("");
        setCommandPaletteIndex(0);
        return;
      }
      if (e.key === "Escape" && commandPaletteOpen) {
        setCommandPaletteOpen(false);
        setCommandPaletteQuery("");
        return;
      }
      if (e.key === "Escape" && abortRef.current) {
        setTurnStopped(true);
        abortRef.current.abort();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [commandPaletteOpen]);

  // Milestone AU — tap a queued chip to pull its text back into the input for
  // editing (the input IS the editor). Never clobber something being typed.
  function reclaimQueued(index: number) {
    if (input.trim()) return;
    const text = queuedMsgs[index];
    setQueuedMsgs((q) => q.filter((_, i) => i !== index));
    setInput(text);
    inputRef.current?.focus();
  }

  // Milestone AU — drain the type-ahead queue: whenever the turn (and any
  // pending approval) finishes, send the next queued message.
  useEffect(() => {
    if (loading || historyLoading || pendingApproval || queuedMsgs.length === 0) return;
    const next = queuedMsgs[0];
    setQueuedMsgs((q) => q.slice(1));
    // A queued built-in (Milestone AW) runs locally instead of being sent.
    if (runBuiltin(next)) return;
    sendUserMessage(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading, historyLoading, pendingApproval, queuedMsgs]);

  // Milestone AW — slash-command menu, derived from the input. Esc dismisses
  // it (slashDismissed resets on the next keystroke); the skills list loads
  // once, the first time a "/" opens the menu.
  const slashQ = slashDismissed ? null : slashQuery(input);
  const slashMatches = slashQ !== null ? filterCommands(mergeCommands(slashSkills), slashQ) : [];
  const slashOpen = slashMatches.length > 0;
  useEffect(() => {
    if (slashQ === null || slashFetchedRef.current || !token) return;
    slashFetchedRef.current = true;
    getSkills(token).then(setSlashSkills).catch(() => {});
  }, [slashQ, token]);
  useEffect(() => setSlashIndex(0), [slashQ]);

  function completeSlash(name: string) {
    setInput(completeCommand(name));
    inputRef.current?.focus();
  }

  function handleInputKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (slashOpen) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setSlashIndex((i) => (i + 1) % slashMatches.length);
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setSlashIndex((i) => (i - 1 + slashMatches.length) % slashMatches.length);
      } else if (e.key === "Tab" || e.key === "Enter") {
        // Enter completes while the menu is open; the send is the next Enter
        // (completion adds a space, which closes the menu).
        e.preventDefault();
        completeSlash(slashMatches[slashIndex].name);
      } else if (e.key === "Escape") {
        // Close the menu only — stopPropagation keeps the global Esc handler
        // (stream interrupt) from firing while the menu is open.
        e.preventDefault();
        e.stopPropagation();
        setSlashDismissed(true);
      }
      return;
    }
    if (shouldSubmitComposer({
      key: e.key,
      shiftKey: e.shiftKey,
      isComposing: e.nativeEvent.isComposing,
    })) {
      e.preventDefault();
      e.currentTarget.form?.requestSubmit();
    }
  }

  function attachImage(file: File | null) {
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      toast("Only image attachments are supported", "error");
      return;
    }
    if (loading || pendingApproval) {
      toast("Wait for the current turn before attaching an image", "info");
      return;
    }
    setAttachedImage(file);
  }

  function removeAttachedImage() {
    setAttachedImage(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
  }

  function handleComposerPaste(e: React.ClipboardEvent<HTMLTextAreaElement>) {
    const image = firstImage(e.clipboardData.files);
    if (!image) return;
    e.preventDefault();
    attachImage(image);
  }

  function handleComposerDragEnter(e: React.DragEvent<HTMLFormElement>) {
    if (![...e.dataTransfer.items].some((item) => item.kind === "file")) return;
    e.preventDefault();
    composerDragDepthRef.current += 1;
    setComposerDragActive(true);
  }

  function handleComposerDragLeave(e: React.DragEvent<HTMLFormElement>) {
    e.preventDefault();
    composerDragDepthRef.current = Math.max(0, composerDragDepthRef.current - 1);
    if (composerDragDepthRef.current === 0) setComposerDragActive(false);
  }

  function handleComposerDrop(e: React.DragEvent<HTMLFormElement>) {
    e.preventDefault();
    composerDragDepthRef.current = 0;
    setComposerDragActive(false);
    const image = firstImage(e.dataTransfer.files);
    if (image) attachImage(image);
    else if (e.dataTransfer.files.length > 0) toast("Only image attachments are supported", "error");
  }

  // Milestone AW — built-ins run locally, never reaching the backend. Returns
  // true when the text was a built-in (callers skip the normal send).
  function runBuiltin(text: string): boolean {
    const builtin = matchBuiltin(text);
    if (!builtin) return false;
    if (builtin === "clear") {
      setMessages([]);
    } else if (builtin === "settings") {
      router.push("/settings");
    } else if (builtin === "help") {
      setMessages((prev) => [
        ...prev,
        { role: "jarvis", text: helpText(mergeCommands(slashSkills)), time: Date.now() },
      ]);
    }
    return true;
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if (!token || historyLoading) return;
    // Busy → queue instead of dropping the keystroke (Milestone AU). Built-ins
    // queue too — the drain runs them once the turn finishes.
    if (loading || pendingApproval) {
      if (text) {
        setQueuedMsgs((q) => [...q, text]);
        setInput("");
      }
      return;
    }
    if (!text && !attachedImage) return;

    setInput("");
    if (runBuiltin(text)) return;
    if (attachedImage) {
      await sendUserMessageWithImage(text || DEFAULT_IMAGE_PROMPT, attachedImage);
    } else {
      await sendUserMessage(text);
    }
  }

  async function sendUserMessageWithImage(text: string, image: File) {
    if (!token) return;
    const imageUrl = URL.createObjectURL(image);
    setMessages((prev) => [...prev, { role: "user", text, time: Date.now(), imageUrl }]);
    setAttachedImage(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
    setLoading(true);

    try {
      const res = await sendMessageWithImage(text, sessionId, image, token);
      handleChatResponse(res);
    } catch {
      toast(CONN_ERROR, "error");
      setMessages((prev) => [
        ...prev,
        { role: "jarvis", text: CONN_ERROR, time: Date.now() },
      ]);
    } finally {
      setLoading(false);
      inputRef.current?.focus();
    }
  }

  async function handleApproval(approved: boolean) {
    if (!token || !pendingApproval) return;
    const { id, via } = pendingApproval;
    setPendingApproval(null);
    if (via === "device") {
      // Socket-origin approval — answer over the socket; the continuation
      // arrives asynchronously as display/speak messages, so no loading state.
      deviceRef.current?.send(JSON.stringify({ type: "approval_response", id, approved }));
      return;
    }
    setLoading(true);

    try {
      handleChatResponse(await approveAction(id, approved, token));
    } catch {
      toast(CONN_ERROR, "error");
      setMessages((prev) => [
        ...prev,
        { role: "jarvis", text: CONN_ERROR, time: Date.now() },
      ]);
    } finally {
      setLoading(false);
      inputRef.current?.focus();
    }
  }

  async function handleMicClick() {
    if (recording) {
      mediaRecorderRef.current?.stop();
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      mediaRecorderRef.current = recorder;
      chunksRef.current = [];

      recorder.ondataavailable = (e) => chunksRef.current.push(e.data);
      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        setRecording(false);
        if (!token) return;

        const blob = new Blob(chunksRef.current, { type: "audio/webm" });
        setLoading(true);
        try {
          const text = await transcribeAudio(blob, token);
          setInput(text);
        } catch {
          setMessages((prev) => [
            ...prev,
            { role: "jarvis", text: "Couldn't process the audio just now — Jarvis may be reconnecting. Try again in a moment.", time: Date.now() },
          ]);
        } finally {
          setLoading(false);
          inputRef.current?.focus();
        }
      };

      recorder.start();
      setRecording(true);
    } catch {
      setMessages((prev) => [
        ...prev,
        { role: "jarvis", text: "Couldn't access the microphone.", time: Date.now() },
      ]);
    }
  }

  async function playWavBlob(blob: Blob, onEnded?: () => void, onAudio?: (a: HTMLAudioElement) => void) {
    try {
      const url  = URL.createObjectURL(blob);
      const audio = new Audio(url);
      playingAudioRef.current = audio;
      onAudio?.(audio);

      // Route TTS audio through Web Audio API so the orb can visualise it.
      const audioCtx = new AudioContext();
      await audioCtx.resume();
      const source   = audioCtx.createMediaElementSource(audio);
      const analyser = audioCtx.createAnalyser();
      analyser.fftSize = 256;  // 128 frequency bins — enough for 128 radial bars
      source.connect(analyser);
      analyser.connect(audioCtx.destination);

      setOrbAnalyser(analyser);
      audio.onended = () => {
        if (playingAudioRef.current === audio) playingAudioRef.current = null;
        URL.revokeObjectURL(url);
        setOrbAnalyser(null);
        audioCtx.close();
        onEnded?.();
      };
      await audio.play();
    } catch {
      setOrbAnalyser(null);
      onEnded?.();  // still release the server's echo gate on playback failure
    }
  }

  async function handleSpeak(text: string) {
    if (!token) return;
    // No TTS voice installed → the backend can only error. Point at the fix.
    if (setupStatus !== null && !setupStatus.voice.kokoro && !setupStatus.voice.piper) {
      setMessages((prev) => [
        ...prev,
        { role: "jarvis", text: "Text-to-speech isn't installed yet — add a voice in Settings → System → Components.", time: Date.now() },
      ]);
      return;
    }
    try {
      await playWavBlob(await synthesizeSpeech(text, token));
    } catch {
      setOrbAnalyser(null);
      setMessages((prev) => [
        ...prev,
        { role: "jarvis", text: "Error generating speech.", time: Date.now() },
      ]);
    }
  }

  // The always-listen toggle only starts/stops mic streaming — the /device
  // socket itself stays open for events/display/approvals regardless.
  function stopAlwaysListening() {
    audioContextRef.current?.close();
    audioContextRef.current = null;
    micStreamRef.current?.getTracks().forEach((t) => t.stop());
    micStreamRef.current = null;
    alwaysListeningRef.current = false;
    setAlwaysListening(false);
    setVoiceState("idle");
  }

  async function startAlwaysListening() {
    if (!token) return;
    // Without the wake-word model the server-side detector can never fire —
    // the UI would claim "Listening for 'hey jarvis'..." forever. Say so instead.
    if (setupStatus !== null && !setupStatus.voice.wakeword) {
      setMessages((prev) => [
        ...prev,
        { role: "jarvis", text: "Voice isn't set up yet — install the “Hey Jarvis” wake word and a voice in Settings → System → Components.", time: Date.now() },
      ]);
      return;
    }
    if (!deviceRef.current?.isOpen()) {
      setMessages((prev) => [
        ...prev,
        { role: "jarvis", text: "Couldn't start always-listening mode.", time: Date.now() },
      ]);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      micStreamRef.current = stream;

      const audioContext = new AudioContext({ sampleRate: 16000 });
      audioContextRef.current = audioContext;
      await audioContext.audioWorklet.addModule("/pcm-worklet.js");

      const source = audioContext.createMediaStreamSource(stream);
      const workletNode = new AudioWorkletNode(audioContext, "pcm-worklet");
      workletNode.port.onmessage = (e: MessageEvent<Float32Array>) => {
        const float32 = e.data;
        const int16 = new Int16Array(float32.length);
        for (let i = 0; i < float32.length; i++) {
          const s = Math.max(-1, Math.min(1, float32[i]));
          int16[i] = s < 0 ? s * 32768 : s * 32767;
        }
        // Read the ref per-frame so a socket reconnect is picked up seamlessly;
        // send() checks the socket is open and drops the frame otherwise.
        deviceRef.current?.send(int16.buffer);
      };
      source.connect(workletNode);

      alwaysListeningRef.current = true;
      setAlwaysListening(true);
      setVoiceState("listening");
    } catch {
      setMessages((prev) => [
        ...prev,
        { role: "jarvis", text: "Couldn't start always-listening mode.", time: Date.now() },
      ]);
      stopAlwaysListening();
    }
  }

  function handleToggleAlwaysListening() {
    if (alwaysListening) {
      stopAlwaysListening();
    } else {
      startAlwaysListening();
    }
  }

  useEffect(() => stopAlwaysListening, []);

  // Derive orb animation state from existing state — no extra setState needed.
  const orbState: "idle" | "thinking" | "speaking" | "listening" =
    loading               ? "thinking"
    : orbAnalyser !== null  ? "speaking"
    : voiceState === "processing" ? "thinking"
    : (recording || voiceState === "awake") ? "listening"
    : "idle";
  const currentChatStatus = historyLoading ? "Loading conversation" : pendingApproval ? "Awaiting approval" : activeTool ? `Using ${activeTool.name}` : loading ? "Thinking" : turnStopped ? "Stopped" : "Idle";
  const localVoice = setupStatus?.voice.local;
  const voicePipeline = localVoice && localVoice.state !== "off"
    ? { value: localVoice.state, detail: localVoice.detail, active: localVoice.state !== "error" }
    : { value: VOICE_STATE_LABEL[alwaysListening ? voiceState : "idle"], detail: alwaysListening ? "Browser microphone session" : "Enable always-listen or native voice", active: alwaysListening };
  const paletteCommands = [
    ["focus", "Focus composer", "Start typing a request"],
    ["gaming", "Gaming mode", "Ask Jarvis to run your gaming scene"],
    ["listen", alwaysListening ? "Stop always-listening" : "Start always-listening", "Toggle browser microphone mode"],
    ["stop", "Stop response", "Cancel the current response or audio"],
    ["settings", "Open settings", "Configure integrations and voice"],
  ] as const;
  const visiblePaletteCommands = paletteCommands.filter(([id, label, detail]) => `${id} ${label} ${detail}`.toLowerCase().includes(commandPaletteQuery.toLowerCase()));

  // The auth token lives in localStorage, so the initial render cannot know
  // whether this browser is signed in. Never return an empty document here:
  // if hydration or client navigation is delayed, a blank page strands the
  // user with no way to reach the sign-in form.
  if (!token) return (
    <main className="relative flex min-h-screen items-center justify-center overflow-hidden px-4 py-10">
      <div className="w-full max-w-sm space-y-4 text-center">
        <h1 className="font-orbitron text-xl font-semibold tracking-[0.3em] text-zinc-100">JARVIS</h1>
        <p className="font-hudmono text-[11px] uppercase tracking-[0.2em] text-zinc-500">Preparing your workspace</p>
        <Link href="/login" className="button-primary inline-block px-4 py-3 text-sm font-medium">
          Open sign in
        </Link>
      </div>
    </main>
  );

  return (
    <div className="app-viewport flex flex-col text-zinc-100">
      <a href="#main" className="skip-link">Skip to main content</a>
      {/* Milestone BL — VS Code-style sectioning: [sidebar | editor+panel]
          over a full-width status bar. The dock sits in the workspace column
          so its bottom position spans the chat only, not the sidebar. */}
      <div className="flex min-h-0 min-w-0 flex-1">
      <Sidebar
        connected={connected}
        timers={timers}
        queuedMsgs={queuedMsgs}
        sessions={sessions}
        activeSessionId={sessionId ?? "main"}
        onSelectSession={(id) => void switchSession(id)}
        onNewChat={newChat}
        onRenameSession={handleRenameSession}
        onDeleteSession={handleDeleteSession}
        onSearchSessions={handleSearchSessions}
        unreadActivity={activityState.unread_count}
        runningTasks={activityState.running_tasks.length}
        scheduledCount={scheduledState.reminders.length + scheduledState.schedules.length + scheduledState.timers.length}
        dockedOrb={messages.length > 0 ? (
          <div className="orb-glow rounded-full">
            <JarvisOrb state={orbState} analyser={orbAnalyser} size={78} />
          </div>
        ) : undefined}
        onHelp={() => setShowHelp(true)}
        onActivity={openActivity}
        onScheduled={openScheduled}
        onReclaimQueued={reclaimQueued}
        onSignOut={() => { localStorage.removeItem("token"); router.replace("/login"); }}
      />
      <ActivityCenter
        open={activityOpen}
        items={activityState.items}
        runningTasks={activityState.running_tasks}
        currentStatus={currentChatStatus}
        onClose={closeActivity}
        onDismiss={handleDismissActivity}
        onEnableNotifications={enableNotifications}
      />
      <ScheduledCenter
        open={scheduledOpen}
        reminders={scheduledState.reminders}
        schedules={scheduledState.schedules}
        timers={scheduledState.timers}
        onClose={closeScheduled}
        onCancelReminder={handleCancelReminder}
        onToggleSchedule={handleToggleSchedule}
        onDeleteSchedule={handleDeleteSchedule}
      />
      {/* Milestone BM — the workspace area hosts the chat column plus the
          independent terminal/browser panels (drag-to-dock, resizable). */}
      <WorkspaceArea
        open={openPanels}
        token={token}
        remote={!!setupStatus?.connection?.remote_restrictions}
        onClose={closePanel}
      >
      <main id="main" tabIndex={-1} className="relative flex min-h-0 min-w-0 flex-1 flex-col">

      {/* Milestone BH/BK — workspace toolbar in a full-width top bar. Desktop
          height matches the dock header (h-12) so the two read as one
          continuous strip; mobile is taller with left padding to clear the
          sidebar's floating hamburger. */}
      <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-white/[0.07] bg-gradient-to-r from-[#0d1118] via-[#0b0e14] to-[#090b10] pl-16 pr-2 sm:h-12 sm:pl-5 sm:pr-3">
        <div className="flex min-w-0 items-center gap-2">
          <span
            className={`h-1.5 w-1.5 shrink-0 rounded-full ${
              loading || historyLoading || pendingApproval ? "animate-pulse bg-amber-400" : connected ? "bg-emerald-400" : "bg-zinc-600"
            }`}
            aria-hidden="true"
          />
          <p role="status" className="truncate font-hudmono text-[10px] uppercase tracking-[0.16em] text-zinc-500">{currentChatStatus}</p>
        </div>
        <WorkspacePanels
          token={token}
          remote={!!setupStatus?.connection?.remote_restrictions}
          dots={wsDots}
          openPanels={openPanels}
          onTogglePanel={togglePanel}
          onClearDot={(key) => setWsDots((d) => ({ ...d, [key]: false }))}
          onHelp={() => setShowHelp(true)}
          onActivity={openActivity}
          onScheduled={openScheduled}
          onSignOut={() => { localStorage.removeItem("token"); router.replace("/login"); }}
        />
        <Link href="/desk" className="hidden rounded border border-line px-2 py-1 font-hudmono text-[10px] uppercase tracking-wider text-zinc-500 hover:text-cyan-300 sm:block">Desk</Link>
      </header>

      <section aria-label="Dorm dashboard" className="mx-4 mt-3 grid shrink-0 grid-cols-2 gap-2 sm:mx-6 sm:grid-cols-4">
        {[
          [connected ? "Connected" : "Reconnecting", "Jarvis link", connected],
          [voicePipeline.value, "Voice pipeline", voicePipeline.active, voicePipeline.detail],
          [health?.voice?.state ?? "checking", "Voice engine", health?.voice?.state === "ready"],
          [setupStatus?.homeassistant.configured ? "ready" : "not connected", "Room controls", !!setupStatus?.homeassistant.configured],
        ].map(([value, label, ok, detail]) => (
          <div key={String(label)} className="surface-card px-3 py-2">
            <p className={`font-hudmono text-[10px] uppercase tracking-[0.14em] ${ok ? "text-accent" : "text-zinc-500"}`}>{String(value)}</p>
            <p className="mt-1 text-[10px] uppercase tracking-[0.12em] text-zinc-600">{String(label)}</p>
            {detail && <p className="mt-1 truncate text-[10px] text-zinc-500" title={String(detail)}>{String(detail)}</p>}
          </div>
        ))}
      </section>

      {localVoice?.state === "speaking" && !loading && (
        <div className="mx-4 mt-3 flex shrink-0 items-center justify-between rounded-lg border border-emerald-900/50 bg-emerald-950/20 px-4 py-2.5 sm:mx-6">
          <span className="text-sm text-emerald-100">Jarvis is speaking on this PC.</span>
          <button type="button" onClick={handleStop} className="rounded-md border border-red-500/40 px-3 py-1.5 text-xs text-red-200 hover:bg-red-950/40">■ Stop speaker</button>
        </div>
      )}

      {(loading || pendingApproval) && (
        <section aria-label="Current request" className="surface-card mx-4 mt-3 flex shrink-0 items-center justify-between gap-3 border-cyan-900/50 px-4 py-3 sm:mx-6">
          <div className="min-w-0">
            <p className="font-hudmono text-[10px] uppercase tracking-[0.18em] text-cyan-400">Now doing</p>
            <p className="mt-1 truncate text-sm text-zinc-100">
              {pendingApproval ? "Waiting for your approval" : activeTool ? `Using ${activeTool.name}` : "Generating a response"}
            </p>
            <p className="mt-1 truncate text-[11px] text-zinc-500">
              {pendingApproval ? "Jarvis will continue after you choose." : activeTool?.detail || `Elapsed ${(turnElapsed / 1000).toFixed(1)} seconds`}
            </p>
          </div>
          {loading && abortRef.current && (
            <button type="button" onClick={handleStop} className="shrink-0 rounded-lg border border-red-500/40 bg-red-950/30 px-3 py-2 text-xs font-medium text-red-200 transition-colors hover:bg-red-900/40">
              ■ Stop response <span className="ml-1 text-red-400">Esc</span>
            </button>
          )}
        </section>
      )}

      <section aria-label="Room controls" className="surface-card mx-4 mt-3 shrink-0 px-4 py-3 sm:mx-6">
        <div className="flex items-center justify-between gap-3">
          <div>
            <p className="font-hudmono text-[10px] uppercase tracking-[0.18em] text-cyan-400">Room controls</p>
            <p className="mt-1 text-xs text-zinc-500">Direct Home Assistant light controls — no AI wait.</p>
          </div>
          {setupStatus?.homeassistant.configured && (
            <div className="flex items-center gap-3"><button type="button" onClick={() => setRoomExpanded((value) => !value)} className="text-xs text-zinc-400 hover:text-cyan-300">{roomExpanded ? "Collapse" : "Expand"}</button><button type="button" onClick={() => setRoomSetupOpen(true)} className="text-xs text-zinc-400 hover:text-cyan-300">Room setup</button><button type="button" onClick={() => void refreshRoomLights()} disabled={roomLoading} className="text-xs text-zinc-400 hover:text-cyan-300 disabled:opacity-40">{roomLoading ? "Refreshing…" : "Refresh"}</button></div>
          )}
        </div>
        {!setupStatus?.homeassistant.configured ? (
          <div className="mt-3 flex items-center justify-between gap-3 rounded-lg border border-amber-900/40 bg-amber-950/15 p-3">
            <div><p className="text-sm text-amber-100">Connect Home Assistant to start room setup.</p><p className="mt-1 text-xs text-amber-300/60">Then Jarvis will discover lights automatically.</p></div>
            <Link href="/settings" className="shrink-0 text-xs text-cyan-300 hover:text-cyan-100">Set up →</Link>
          </div>
        ) : roomError ? <div className="mt-3 rounded-lg border border-red-900/40 bg-red-950/15 p-3 text-sm text-red-200"><p>{roomError}</p><button type="button" onClick={() => void refreshRoomLights()} className="mt-2 text-xs text-red-300 underline">Try again</button></div> : roomLights.length === 0 && !roomLoading ? (
          <div className="mt-3 rounded-lg border border-line bg-black/15 p-3 text-sm text-zinc-300">
            <p>Room setup: 1. Home Assistant connected ✓  2. No lights discovered yet  3. Add or expose a light in Home Assistant, then refresh.</p>
          </div>
        ) : roomExpanded ? (
          <>
            <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
              {roomLights.map((light) => {
                const on = light.state === "on";
                return <div key={light.id} className={`rounded-lg border px-3 py-2.5 ${on ? "border-cyan-500/40 bg-cyan-950/30" : "border-line bg-black/15"}`}><button type="button" onClick={() => void toggleRoomLight(light)} disabled={!light.available || roomBusy === light.id} className="flex w-full items-center justify-between text-left disabled:opacity-40">
                  <span className="min-w-0"><span className="block truncate text-sm text-zinc-100">{light.name}</span><span className="mt-0.5 block text-[10px] uppercase tracking-wider text-zinc-500">{light.available ? (on ? "On · tap to turn off" : "Off · tap to turn on") : "Unavailable"}</span></span><span className={`ml-3 h-2.5 w-2.5 shrink-0 rounded-full ${on ? "bg-cyan-300 shadow-[0_0_10px_rgba(103,232,249,.8)]" : "bg-zinc-700"}`} />
                </button>{on && <div className="mt-2 flex gap-1 border-t border-cyan-900/30 pt-2">{[25, 60, 100].map((level) => <button key={level} type="button" onClick={() => void setLightBrightness(light, level)} disabled={roomBusy === light.id} className="rounded border border-cyan-900/50 px-1.5 py-0.5 text-[10px] text-cyan-200 hover:bg-cyan-900/30 disabled:opacity-40">{level}%</button>)}</div>}</div>;
              })}
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line/70 pt-3">
              <span className="mr-1 font-hudmono text-[10px] uppercase tracking-wider text-zinc-600">Try a scene</span>
              {[["Gaming", "Jarvis, gaming mode please"], ["Study", "Jarvis, study mode please"], ["Sleep", "Jarvis, turn off the room lights"]].map(([label, prompt]) => (
                <button key={label} type="button" onClick={() => void sendUserMessage(prompt, true)} disabled={loading || !!pendingApproval} className="rounded-md border border-line px-2.5 py-1 text-xs text-zinc-300 transition-colors hover:border-cyan-800 hover:text-cyan-200 disabled:opacity-40">{label}</button>
              ))}
              <button type="button" onClick={() => void turnOffAllRoomLights()} disabled={!!roomBusy || !roomLights.some((light) => light.state === "on")} className="rounded-md border border-red-900/60 px-2.5 py-1 text-xs text-red-300 transition-colors hover:bg-red-950/30 disabled:opacity-40">All off</button>
              <span className="text-[10px] text-zinc-600">Room setup: connected ✓ · {roomLights.length} light{roomLights.length === 1 ? "" : "s"} discovered ✓</span>
            </div>
          </>
        ) : <p className="mt-3 text-xs text-zinc-500">{roomLights.filter((light) => light.state === "on").length} on · {roomLights.length} discovered · Expand to control</p>}
      </section>

      {roomSensors.length > 0 && <section aria-label="Room status" className="surface-card mx-4 mt-3 shrink-0 px-4 py-3 sm:mx-6"><p className="font-hudmono text-[10px] uppercase tracking-[0.18em] text-cyan-400">Room status</p><div className="mt-3 flex flex-wrap gap-2">{roomSensors.map((sensor) => <div key={sensor.id} className="rounded-md border border-line bg-black/15 px-2.5 py-1.5"><p className="text-[10px] uppercase tracking-wider text-zinc-500">{sensor.name}</p><p className={`mt-1 text-xs ${sensor.available ? "text-zinc-200" : "text-zinc-600"}`}>{sensor.available ? `${sensor.state}${sensor.unit ? ` ${sensor.unit}` : ""}` : "Unavailable"}</p></div>)}</div></section>}

      {/* Milestone AQ — update-available banner */}
      {update?.available && !updateDismissed && (
        <div className="surface-card mx-4 mt-3 flex shrink-0 items-center justify-between gap-3 px-3 py-2 sm:mx-6">
          <span className="text-xs text-zinc-300">
            <span className="text-zinc-100">Update available</span>
            {" — "}Jarvis v{update.latest} is ready to install.
          </span>
          <span className="flex items-center gap-3 shrink-0">
            {update.url && (
              <a
                href={update.url}
                target="_blank"
                rel="noreferrer"
                className="text-xs text-accent hover:text-cyan-200 underline"
              >
                download
              </a>
            )}
            <button
              onClick={() => setUpdateDismissed(true)}
              aria-label="Dismiss update notice"
              className="text-xs text-zinc-500 hover:text-zinc-200 transition-colors cursor-pointer"
            >
              ✕
            </button>
          </span>
        </div>
      )}

      {/* No brain configured — the one state where Jarvis can't answer anything.
          Shown persistently so a user who skipped the Brain step isn't left
          guessing why every message fails. */}
      {setupStatus !== null && !brainReady && (
        <div className="mx-4 mt-2 flex shrink-0 items-center gap-2 rounded-lg border border-amber-800/40 bg-amber-950/20 px-3 py-2 text-xs text-amber-300/90 sm:mx-6">
          <span>⚠</span> Jarvis has no AI brain yet — nothing will answer until one is set up.
          <Link href="/settings" className="text-amber-200 underline hover:text-amber-100">
            Set one up in Settings
          </Link>
        </div>
      )}

      {/* Milestone AC follow-up — calm connection status instead of scary errors */}
      {!connected && (
        <div className="mx-4 mt-2 flex shrink-0 items-center gap-2 rounded-lg border border-amber-800/40 bg-amber-950/20 px-3 py-2 text-xs text-amber-300/90 sm:mx-6">
          <span className="hud-blink">⟳</span> Connecting to Jarvis…
        </div>
      )}

      {/* Main transcript / welcome workspace */}
      <div className="flex-1 relative overflow-hidden">
        <div className="relative h-full overflow-y-auto px-4 py-5 sm:px-8">
          {messages.length === 0 && (
            <div className="mx-auto flex min-h-full max-w-2xl flex-col items-center justify-center pb-8 pt-12 text-center">
              <div className="orb-glow mb-7 rounded-full">
                <JarvisOrb state={orbState} analyser={orbAnalyser} size={150} />
              </div>
              <h1 className="text-hero text-[1.7rem] font-semibold tracking-tight sm:text-4xl">What should we do, sir?</h1>
              <p className="mt-2.5 text-sm text-zinc-500">Choose a place to start, or ask anything below.</p>
              <div className="mt-8 grid w-full grid-cols-1 gap-2 sm:grid-cols-2">
                {SUGGESTIONS.slice(0, 4).map((suggestion) => (
                  <button
                    key={suggestion}
                    onClick={() => sendUserMessage(suggestion)}
                    disabled={loading || !!pendingApproval}
                    className="surface-card min-h-20 px-4 py-3 text-left text-sm text-zinc-300 transition-all duration-150 hover:-translate-y-0.5 hover:border-cyan-500/30 hover:text-white hover:shadow-[0_0_24px_rgba(34,211,238,0.07),0_10px_28px_rgba(0,0,0,0.35)] disabled:opacity-40"
                  >
                    {suggestion}
                  </button>
                ))}
              </div>
              <button
                onClick={() => setShowHelp(true)}
                className="mt-5 text-xs text-zinc-500 underline decoration-zinc-700 underline-offset-4 hover:text-zinc-300"
              >
                See everything Jarvis can do
              </button>
            </div>
          )}
          <div className="mx-auto max-w-3xl space-y-4">
          {messages.map((msg, i) => {
            // Streaming placeholder — don't render an empty holo panel before the first token.
            if (msg.role === "jarvis" && !msg.text && !msg.imageUrl) return null;
            const nav = siblingNav(msg.siblings, msg.id);
            const isEditing = editing?.index === i;
            const busy = loading || historyLoading || !!pendingApproval;
            return (
            <div key={i} className={`msg-in flex items-end gap-2 ${msg.role === "user" ? "justify-end" : "justify-start"}`}>
              {/* Milestone BG — edit-and-resend, only once the message has a
                  server id and never on image turns (the image isn't stored). */}
              {msg.role === "user" && msg.id !== undefined && !isEditing && !msg.imageUrl && !hasImageMarker(msg.text) && (
                <div className="flex shrink-0 flex-col gap-1 pb-1.5 text-xs">
                  <button
                    type="button"
                    onClick={() => setEditing({ index: i, id: msg.id!, text: msg.text })}
                    disabled={busy}
                    className="text-zinc-600 transition-colors hover:text-zinc-300 disabled:opacity-40"
                  >
                    Edit
                  </button>
                </div>
              )}
              <div className={`flex max-w-[85%] flex-col sm:max-w-[75%] ${msg.role === "user" ? "items-end" : "items-start"} ${isEditing ? "w-full" : ""}`}>
                {msg.tools && msg.tools.length > 0 && (
                  <ToolCallsBadge tools={msg.tools} details={msg.toolDetails} />
                )}
                <div
                  className={`px-4 py-2.5 text-sm leading-relaxed ${
                    msg.role === "user"
                      ? "bubble-user whitespace-pre-wrap rounded-2xl rounded-br-md"
                      : "bubble-jarvis rounded-2xl rounded-bl-md text-zinc-100"
                  } ${isEditing ? "w-full" : ""}`}
                >
                  {msg.imageUrl && (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={msg.imageUrl} alt="Attached" className="rounded-sm mb-1.5 max-h-48 object-contain" />
                  )}
                  {isEditing ? (
                    <div>
                      <textarea
                        value={editing.text}
                        onChange={(e) => setEditing({ ...editing, text: e.target.value })}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                            e.preventDefault();
                            void submitEdit();
                          } else if (e.key === "Escape") {
                            // Close the editor only — keep the global Esc
                            // (stream interrupt) out of it.
                            e.preventDefault();
                            e.stopPropagation();
                            setEditing(null);
                          }
                        }}
                        rows={2}
                        autoFocus
                        aria-label="Edit message"
                        className="min-h-14 w-full resize-y bg-transparent text-sm leading-relaxed outline-none"
                      />
                      <div className="mt-1 flex justify-end gap-2">
                        <button
                          type="button"
                          onClick={() => setEditing(null)}
                          className="rounded-md px-2 py-1 text-xs text-zinc-400 transition-colors hover:bg-white/10 hover:text-zinc-200"
                        >
                          Cancel
                        </button>
                        <button
                          type="button"
                          onClick={() => void submitEdit()}
                          disabled={!editing.text.trim() || busy}
                          className="button-primary px-2.5 py-1 text-xs"
                        >
                          Send
                        </button>
                      </div>
                    </div>
                  ) : msg.role === "jarvis" ? <MessageContent text={msg.text} /> : msg.text}
                </div>
                <div className="flex items-center gap-2 mt-1 px-1">
                  <span className="font-hudmono text-[10px] text-zinc-600">
                    {msg.role === "user" ? "You" : "Jarvis"} // {formatTime(msg.time)}
                  </span>
                  {/* Milestone BG — a reply the user stopped mid-stream */}
                  {msg.interrupted && (
                    <span className="rounded border border-amber-700/40 bg-amber-950/30 px-1.5 py-0.5 font-hudmono text-[10px] text-amber-400">
                      ⚠ interrupted
                    </span>
                  )}
                  {/* Milestone BG — branch navigation between sibling versions */}
                  {nav && (
                    <span className="flex items-center gap-0.5 font-hudmono text-[10px] text-zinc-500">
                      <button
                        type="button"
                        onClick={() => { if (nav.prev !== null) void handleBranch(nav.prev); }}
                        disabled={nav.prev === null || busy}
                        aria-label="Previous version"
                        className="px-1 text-zinc-600 transition-colors hover:text-zinc-300 disabled:opacity-30"
                      >
                        ‹
                      </button>
                      {nav.index + 1}/{nav.count}
                      <button
                        type="button"
                        onClick={() => { if (nav.next !== null) void handleBranch(nav.next); }}
                        disabled={nav.next === null || busy}
                        aria-label="Next version"
                        className="px-1 text-zinc-600 transition-colors hover:text-zinc-300 disabled:opacity-30"
                      >
                        ›
                      </button>
                    </span>
                  )}
                </div>
              </div>
              {msg.role === "jarvis" && (
                <div className="flex shrink-0 flex-col gap-1 pb-1.5 text-xs">
                  <CopyButton
                    text={msg.text}
                    label="Copy reply"
                    className="text-zinc-600 transition-colors hover:text-zinc-300"
                  />
                  <button
                    type="button"
                    onClick={() => handleSpeak(msg.text)}
                    className="text-zinc-600 transition-colors hover:text-zinc-300"
                  >
                    Play
                  </button>
                  {/* Milestone BG — regenerate as a sibling branch */}
                  {msg.id !== undefined && (
                    <button
                      type="button"
                      onClick={() => void handleRetry(msg.id!, i)}
                      disabled={busy}
                      className="text-zinc-600 transition-colors hover:text-zinc-300 disabled:opacity-40"
                    >
                      Retry
                    </button>
                  )}
                </div>
              )}
            </div>
            );
          })}
          {loading && (
            <div className="msg-in flex justify-start">
              <div className="surface-card flex flex-col gap-1.5 px-4 py-2.5" role="status" aria-live="polite">
                <div className="flex items-center gap-3">
                  <span className="font-hudmono text-[10px] uppercase tracking-[0.16em] text-zinc-500">{activeTool ? `Using ${activeTool.name}` : "Thinking"}</span>
                  {activeTool?.detail && (
                    <span className="max-w-md truncate font-hudmono text-[10px] normal-case tracking-normal text-zinc-600">{activeTool.detail}</span>
                  )}
                  <span className="hud-loader block w-20 h-[3px]" />
                </div>
                {slowThinking && !activeTool && setupStatus?.llm.provider === "ollama" && (
                  <p className="text-[11px] text-zinc-500">
                    Still thinking — local models can take a few minutes on this hardware.
                  </p>
                )}
              </div>
            </div>
          )}
          {pendingApproval && (
            <div className="msg-in flex justify-start">
              <div className="max-w-[85%] rounded-xl border border-amber-700/40 bg-amber-950/20 px-4 py-3 text-sm sm:max-w-[75%]">
                <p className="mb-1.5 text-[10px] font-medium uppercase tracking-[0.16em] text-amber-500">⚠ Authorization required</p>
                <p className="text-amber-200 whitespace-pre-wrap leading-relaxed mb-3">
                  {pendingApproval.description}
                </p>
                <p className="text-[10px] text-amber-500/80 leading-relaxed mb-3">
                  Jarvis always asks before doing anything that changes your computer or sends
                  anything on your behalf. Denying is always safe.
                </p>
                <div className="flex gap-2">
                  <button
                    onClick={() => handleApproval(true)}
                    disabled={loading}
                    className="rounded-lg border border-amber-400/30 bg-amber-600/80 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-amber-500/80 disabled:opacity-40"
                  >
                    Approve
                  </button>
                  <button
                    onClick={() => handleApproval(false)}
                    disabled={loading}
                    className="rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-200 transition-colors hover:bg-zinc-700 disabled:opacity-40"
                  >
                    Deny
                  </button>
                </div>
              </div>
            </div>
          )}
          <div ref={bottomRef} />
          </div>
        </div>

      </div>{/* end main row */}

      <div className="composer-safe shrink-0 pt-2">
        <div className="relative mx-auto max-w-3xl">
          {attachedImagePreviewUrl && (
            <div className="mb-2 flex items-center gap-2 rounded-xl border border-line bg-zinc-900 p-2">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={attachedImagePreviewUrl} alt="Attached preview" className="h-11 w-11 rounded-lg object-cover" />
              <span className="min-w-0 flex-1 truncate text-xs text-zinc-400">{attachedImage?.name}</span>
              <button
                type="button"
                onClick={removeAttachedImage}
                className="rounded-md px-2 py-1 text-xs text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200"
              >
                Remove
              </button>
            </div>
          )}

          {/* Milestone AW — same slash behavior, now floating above the composer. */}
          {slashOpen && (
            <div className="absolute bottom-full left-0 right-0 z-20 mb-2 overflow-hidden rounded-xl border border-line bg-zinc-900 p-1 shadow-2xl">
              {slashMatches.map((command, index) => (
                <button
                  key={command.name}
                  type="button"
                  onMouseDown={(event) => {
                    event.preventDefault();
                    completeSlash(command.name);
                  }}
                  className={`flex w-full items-baseline gap-2 rounded-lg px-3 py-2 text-left text-xs transition-colors ${
                    index === slashIndex ? "bg-zinc-800 text-zinc-100" : "text-zinc-400 hover:bg-zinc-800/70"
                  }`}
                >
                  <span className="shrink-0 font-medium text-zinc-200">/{command.name}</span>
                  <span className="truncate text-zinc-500">{command.description}</span>
                  {command.kind === "skill" && <span className="ml-auto shrink-0 font-hudmono text-[10px] uppercase text-zinc-600">skill</span>}
                </button>
              ))}
            </div>
          )}

          <form
            onSubmit={handleSubmit}
            onDragEnter={handleComposerDragEnter}
            onDragOver={(e) => e.preventDefault()}
            onDragLeave={handleComposerDragLeave}
            onDrop={handleComposerDrop}
            className={`rounded-[26px] border bg-gradient-to-b from-white/[0.035] to-transparent bg-surface px-3 pb-2.5 pt-2 shadow-[inset_0_1px_0_rgba(255,255,255,0.05),0_16px_48px_rgba(0,0,0,0.45)] backdrop-blur transition-all focus-within:border-cyan-500/40 focus-within:shadow-[inset_0_1px_0_rgba(255,255,255,0.05),0_0_0_3px_rgba(34,211,238,0.07),0_16px_48px_rgba(0,0,0,0.45)] ${composerDragActive ? "border-cyan-500 bg-cyan-950/20" : "border-line"}`}
          >
            {/* Milestone BL — the context chips moved to the status bar. */}
            <div className="flex items-end gap-1">
              <input ref={fileInputRef} type="file" accept="image/*" className="hidden" onChange={(e) => attachImage(e.target.files?.[0] ?? null)} />
              <button type="button" onClick={() => fileInputRef.current?.click()} disabled={loading || !!pendingApproval} title="Attach image" aria-label="Attach image" className="rounded-full p-2 text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200 disabled:opacity-40">
                <ImageIcon />
              </button>
              <textarea
                ref={inputRef}
                rows={1}
                value={input}
                onChange={(e) => {
                  setInput(e.target.value);
                  setSlashDismissed(false);
                }}
                onKeyDown={handleInputKeyDown}
                onPaste={handleComposerPaste}
                placeholder={recording ? "Listening..." : loading || pendingApproval ? "Type ahead — Enter queues it..." : "Ask Jarvis anything..."}
                aria-label="Message Jarvis"
                className="max-h-36 min-h-9 min-w-0 flex-1 resize-none bg-transparent px-2 py-2 text-sm leading-5 text-zinc-100 outline-none placeholder:text-zinc-600"
              />
              <button type="button" onClick={handleMicClick} disabled={loading || historyLoading || !!pendingApproval} title={recording ? "Stop recording" : "Push to talk"} aria-label={recording ? "Stop recording" : "Push to talk"} className={`rounded-full p-2 transition-colors disabled:opacity-40 ${recording ? "bg-red-500/20 text-red-300" : "text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200"}`}>
                <MicIcon />
              </button>
              <button type="button" onClick={handleToggleAlwaysListening} title={alwaysListening ? "Stop always-listening mode" : "Start always-listening mode"} aria-label={alwaysListening ? "Stop always-listening mode" : "Start always-listening mode"} className={`rounded-full p-2 transition-colors ${alwaysListening ? "bg-amber-500/15 text-amber-300" : "text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200"}`}>
                <EarIcon />
              </button>
              <button
                type={loading && abortRef.current ? "button" : "submit"}
                onClick={loading && abortRef.current ? handleStop : undefined}
                disabled={historyLoading || (!(loading && abortRef.current) && !input.trim() && !attachedImage)}
                title={loading && abortRef.current ? "Stop the reply (Esc)" : loading || pendingApproval ? "Queue message" : "Send"}
                aria-label={loading && abortRef.current ? "Stop the reply" : loading || pendingApproval ? "Queue message" : "Send"}
                className="ml-1 flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-b from-cyan-300 to-cyan-500 text-[#04121a] shadow-[inset_0_1px_0_rgba(255,255,255,0.4),0_2px_10px_rgba(34,211,238,0.35)] transition-all hover:brightness-110 disabled:bg-none disabled:bg-zinc-800 disabled:text-zinc-600 disabled:shadow-none"
              >
                {loading && abortRef.current ? <StopIcon /> : <SendIcon />}
              </button>
            </div>
          </form>
        </div>
      </div>

      {/* "What can Jarvis do?" panel — capability discovery for new users */}
      <HelpModal
        open={showHelp}
        onClose={() => setShowHelp(false)}
        setupStatus={setupStatus}
        busy={loading || historyLoading || !!pendingApproval}
        onTry={(ex) => sendUserMessage(ex)}
      />
      </main>

      </WorkspaceArea>
      </div>{/* end sidebar + workspace row */}

      <StatusBar
        connected={connected}
        setupStatus={setupStatus}
        alwaysListening={alwaysListening}
        voiceState={voiceState}
      />

      {commandPaletteOpen && (
        <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/60 px-4 pt-[18vh] backdrop-blur-sm" role="dialog" aria-modal="true" aria-label="Command palette" onMouseDown={() => setCommandPaletteOpen(false)}>
          <div className="w-full max-w-md overflow-hidden rounded-xl border border-cyan-800/60 bg-[#10141c] shadow-2xl" onMouseDown={(event) => event.stopPropagation()}>
            <div className="border-b border-line px-4 py-3"><p className="font-hudmono text-[10px] uppercase tracking-[0.18em] text-cyan-400">Command palette</p><p className="mt-1 text-xs text-zinc-500">Quick controls for the room and this computer.</p></div>
            <input autoFocus value={commandPaletteQuery} onChange={(event) => { setCommandPaletteQuery(event.target.value); setCommandPaletteIndex(0); }} onKeyDown={(event) => { if (event.key === "ArrowDown") { event.preventDefault(); setCommandPaletteIndex((index) => Math.min(index + 1, visiblePaletteCommands.length - 1)); } else if (event.key === "ArrowUp") { event.preventDefault(); setCommandPaletteIndex((index) => Math.max(index - 1, 0)); } else if (event.key === "Enter") { const selected = visiblePaletteCommands[commandPaletteIndex]; if (selected) runPaletteCommand(selected[0]); } }} placeholder="Search commands…" className="w-full border-b border-line bg-black/20 px-4 py-3 text-sm text-zinc-100 outline-none placeholder:text-zinc-600" />
            <div className="p-1.5">
              {visiblePaletteCommands.map(([id, label, detail], index) => (
                <button key={id} type="button" onClick={() => runPaletteCommand(id)} disabled={id === "stop" && !abortRef.current && !playingAudioRef.current} className={`flex w-full items-center justify-between rounded-lg px-3 py-2.5 text-left transition-colors hover:bg-zinc-800 disabled:opacity-35 ${index === commandPaletteIndex ? "bg-zinc-800" : ""}`}>
                  <span><span className="block text-sm text-zinc-100">{label}</span><span className="block text-[11px] text-zinc-500">{detail}</span></span>
                  <span className="font-hudmono text-[10px] text-zinc-600">{id === "focus" ? "↵" : ""}</span>
                </button>
              ))}{visiblePaletteCommands.length === 0 && <p className="px-3 py-4 text-sm text-zinc-500">No matching commands.</p>}
            </div>
            <div className="border-t border-line px-4 py-2 font-hudmono text-[10px] text-zinc-600">Esc to close · Ctrl/⌘ K to toggle</div>
          </div>
        </div>
      )}

      {roomSetupOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 px-4 backdrop-blur-sm" role="dialog" aria-modal="true" aria-label="Room setup" onMouseDown={() => setRoomSetupOpen(false)}>
          <div className="w-full max-w-lg rounded-xl border border-cyan-800/60 bg-[#10141c] p-5 shadow-2xl" onMouseDown={(event) => event.stopPropagation()}>
            <div className="flex items-start justify-between gap-3"><div><p className="font-hudmono text-[10px] uppercase tracking-[0.18em] text-cyan-400">Room setup</p><h2 className="mt-1 text-lg text-zinc-100">Make Jarvis useful in this room.</h2></div><button type="button" onClick={() => setRoomSetupOpen(false)} className="text-zinc-500 hover:text-zinc-200" aria-label="Close room setup">✕</button></div>
            <ol className="mt-5 space-y-3">
              <li className="rounded-lg border border-line p-3"><p className="text-sm text-zinc-100">1. Connect Home Assistant {setupStatus?.homeassistant.configured ? "✓" : ""}</p><p className="mt-1 text-xs text-zinc-500">Add its URL and a long-lived token in Settings.</p>{!setupStatus?.homeassistant.configured && <Link href="/settings" className="mt-2 inline-block text-xs text-cyan-300 hover:text-cyan-100">Open settings →</Link>}</li>
              <li className="rounded-lg border border-line p-3"><p className="text-sm text-zinc-100">2. Discover your lights {roomLights.length > 0 ? `✓ (${roomLights.length})` : ""}</p><p className="mt-1 text-xs text-zinc-500">Jarvis reads the live Home Assistant inventory; no manual entity mapping needed.</p><button type="button" onClick={() => void refreshRoomLights()} disabled={roomLoading || !setupStatus?.homeassistant.configured} className="mt-2 text-xs text-cyan-300 hover:text-cyan-100 disabled:opacity-40">{roomLoading ? "Discovering…" : "Discover lights"}</button></li>
              <li className="rounded-lg border border-line p-3"><p className="text-sm text-zinc-100">3. Save a room phrase {sceneSaved ? "✓" : ""}</p><p className="mt-1 text-xs text-zinc-500">Start from one of these basic scenes, then edit it whenever you want.</p><div className="mt-2 flex flex-wrap gap-2">{[["Gaming", "gaming mode", "on"], ["Study", "study mode", "on"], ["Sleep", "bedtime", "off"]].map(([label, phrase, action]) => <button key={label} type="button" onClick={() => { setScenePhrase(phrase); setSceneAction(action as "on" | "off"); setSceneTarget(""); setSceneSaved(false); }} className="rounded border border-cyan-900/50 px-2 py-1 text-xs text-cyan-200 hover:bg-cyan-950/40">{label}</button>)}</div><div className="mt-3 grid gap-2 sm:grid-cols-2"><input value={scenePhrase} onChange={(event) => { setScenePhrase(event.target.value); setSceneSaved(false); }} placeholder="e.g. gaming mode" className="field-calm px-3 py-2 text-sm" /><select value={sceneAction} onChange={(event) => { setSceneAction(event.target.value as "on" | "off"); setSceneSaved(false); }} className="field-calm px-3 py-2 text-sm"><option value="on">Turn on</option><option value="off">Turn off</option></select><select value={sceneTarget} onChange={(event) => { setSceneTarget(event.target.value); setSceneSaved(false); }} className="field-calm px-3 py-2 text-sm sm:col-span-2"><option value="">All discovered lights</option>{roomLights.map((light) => <option key={light.id} value={light.name}>{light.name}</option>)}</select></div><div className="mt-3 flex gap-3"><button type="button" onClick={() => void saveRoomScene()} disabled={!scenePhrase.trim() || sceneSaving || !roomLights.length} className="text-xs text-cyan-300 hover:text-cyan-100 disabled:opacity-40">{sceneSaving ? "Saving…" : "Save phrase"}</button>{sceneSaved && <button type="button" onClick={() => { setRoomSetupOpen(false); void sendUserMessage(scenePhrase, true); }} className="text-xs text-cyan-300 hover:text-cyan-100">Try it now →</button>}</div></li>
            </ol>
            <div className="mt-5 flex justify-end"><button type="button" onClick={() => setRoomSetupOpen(false)} className="button-primary px-3 py-2 text-xs">Done</button></div>
          </div>
        </div>
      )}
    </div>
  );
}

// Milestone BL — the VS Code-style status bar: environment facts (connection,
// voice, model, origin, approvals) in one quiet strip, replacing the composer
// context chips. Pure display; titles carry the explanations the chips had.
function StatusBar({ connected, setupStatus, alwaysListening, voiceState }: {
  connected: boolean;
  setupStatus: SetupStatus | null;
  alwaysListening: boolean;
  voiceState: VoiceState;
}) {
  return (
    <footer className="flex h-6 shrink-0 items-center justify-between gap-4 border-t border-white/[0.06] bg-[#0a0d13] px-3 font-hudmono text-[10px] uppercase tracking-wider text-zinc-500">
      <div className="flex min-w-0 shrink-0 items-center gap-4">
        <span className="flex items-center gap-1.5" title="Backend connection">
          <span className={`h-1.5 w-1.5 rounded-full ${connected ? "bg-emerald-400" : "animate-pulse bg-amber-400"}`} aria-hidden="true" />
          {connected ? "Connected" : "Connecting"}
        </span>
        <span className="hidden items-center gap-1.5 sm:flex" title="Voice status">
          <span className={`h-1.5 w-1.5 rounded-full ${VOICE_DOT_CLASS[alwaysListening ? voiceState : "idle"]}`} aria-hidden="true" />
          {alwaysListening ? VOICE_STATE_LABEL[voiceState] : "Voice ready"}
        </span>
      </div>
      <div className="flex min-w-0 items-center gap-4">
        <span className="hidden min-w-0 truncate md:inline" title="Active provider and resolved LiteLLM model">
          {setupStatus ? `${setupStatus.llm.provider}${setupStatus.llm.model ? ` · ${setupStatus.llm.model}` : ""}` : "Model · loading"}
        </span>
        <span
          className="shrink-0"
          title={
            setupStatus?.connection?.remote_restrictions
              ? "Connected through the public tunnel; remote-restricted tools are blocked"
              : "Connection origin for this browser"
          }
        >
          Origin · {setupStatus?.connection ? setupStatus.connection.origin : "…"}
        </span>
        <span className="hidden shrink-0 sm:inline" title="Host-mutating actions pause for your approval">
          Approvals · {setupStatus?.approvals ? (setupStatus.approvals.enabled ? "On" : "Off") : "…"}
        </span>
      </div>
    </footer>
  );
}
