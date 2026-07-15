"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { apiBase, approveAction, ChatResponse, DeviceMessage, getChatHistory, getHealth, getSetupStatus, getSkills, HealthInfo, JarvisEvent, SetupStatus, SkillInfo, streamMessage, sendMessageWithImage, synthesizeSpeech, transcribeAudio } from "@/lib/api";
import { SpeakQueue } from "@/lib/speakQueue";
import { completeCommand, filterCommands, helpText, matchBuiltin, mergeCommands, slashQuery } from "@/lib/slashCommands";
import JarvisOrb from "@/app/components/JarvisOrb";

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

// The "?" help panel — capabilities by category with tap-to-try examples.
// `configured` (when present) marks categories that need an integration set up
// first, so a newcomer isn't sent into a "Spotify is not configured" dead end.
const HELP_CATEGORIES: { title: string; examples: string[]; configured?: (s: SetupStatus) => boolean }[] = [
  { title: "Reminders & timers", examples: ["Remind me to call Mom at 6pm", "Set a 10 minute timer"] },
  { title: "Tasks & notes", examples: ["Add 'pay rent' to my tasks", "Take a note about the weekend plan"] },
  { title: "Calendar", examples: ["What's on my calendar today?", "Schedule lunch Friday at noon"], configured: (s) => s.calendar.configured },
  { title: "Email", examples: ["Summarize my unread emails", "Draft a reply to the last email"], configured: (s) => s.email.configured },
  { title: "Web & weather", examples: ["What's the weather this weekend?", "Search the web for the news"] },
  { title: "Music", examples: ["Play some jazz", "Pause the music"], configured: (s) => s.spotify.connected },
];

type Message = { role: "user" | "jarvis"; text: string; time: number; tools?: string[]; imageUrl?: string };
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

function ImageIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="w-4 h-4">
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <circle cx="8.5" cy="9.5" r="1.5" />
      <path d="M21 16l-5-5-4 4-2-2-5 5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export default function ChatPage() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [token, setToken] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [pendingApproval, setPendingApproval] = useState<PendingApproval | null>(null);
  const [recording, setRecording] = useState(false);
  const [alwaysListening, setAlwaysListening] = useState(false);
  const [voiceState, setVoiceState] = useState<VoiceState>("idle");
  const [attachedImage, setAttachedImage] = useState<File | null>(null);
  const [orbAnalyser, setOrbAnalyser] = useState<AnalyserNode | null>(null);
  // Milestone Y — active countdown timers (from timer_set/timer_done/timer_cancelled events)
  const [timers, setTimers] = useState<{ id: number; label: string; endsAt: string }[]>([]);
  const [, setTimerTick] = useState(0); // re-render each second while timers run
  // Milestone AQ — "update available" banner, fed by /health's update object
  const [update, setUpdate] = useState<HealthInfo["update"] | null>(null);
  const [updateDismissed, setUpdateDismissed] = useState(false);
  // Device-socket connection state — drives the calm "connecting" banner.
  const [connected, setConnected] = useState(false);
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
  // Milestone AW — slash commands: skills for the popup (fetched on first "/"),
  // the highlighted row, and whether Esc dismissed the menu for this input.
  const [slashSkills, setSlashSkills] = useState<SkillInfo[]>([]);
  const [slashIndex, setSlashIndex] = useState(0);
  const [slashDismissed, setSlashDismissed] = useState(false);
  const slashFetchedRef = useRef(false);

  useEffect(() => {
    if (timers.length === 0) return;
    const interval = setInterval(() => setTimerTick((t) => t + 1), 1000);
    return () => clearInterval(interval);
  }, [timers.length]);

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
  const inputRef = useRef<HTMLInputElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const deviceWsRef = useRef<WebSocket | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const micStreamRef = useRef<MediaStream | null>(null);
  // Ref mirror of alwaysListening — the device socket effect runs once per
  // token, so its onmessage closure would otherwise see a stale value.
  const alwaysListeningRef = useRef(false);
  const router = useRouter();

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
    getHealth().then((h) => setUpdate(h.update ?? null)).catch(() => {});
    getSetupStatus(token).then(setSetupStatus).catch(() => {});
  }, [token]);

  // Hydrate the transcript from server-side history so navigating to Settings
  // (or a refresh) doesn't blank the chat. Ref-guarded against StrictMode's
  // double effect run; prepended so anything that already arrived stays.
  const historyLoadedRef = useRef(false);
  useEffect(() => {
    if (!token || historyLoadedRef.current) return;
    historyLoadedRef.current = true;
    getChatHistory(token)
      .then((hist) => {
        const restored: Message[] = hist.map((m) => ({
          role: m.role === "user" ? "user" : "jarvis",
          text: m.content,
          // SQLite CURRENT_TIMESTAMP is UTC without a zone suffix.
          time: Date.parse(m.created_at.replace(" ", "T") + "Z"),
        }));
        if (restored.length > 0) setMessages((prev) => [...restored, ...prev]);
      })
      .catch(() => {});
  }, [token]);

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
    if (!token) return;
    if (typeof Notification !== "undefined" && Notification.permission === "default") {
      Notification.requestPermission();
    }

    function handleEvent(event: JarvisEvent) {
      const notify = (title: string, body: string) => {
        if (typeof Notification !== "undefined" && Notification.permission === "granted") {
          new Notification(title, { body });
        }
      };
      if (event.type === "reminder") {
        notify("Jarvis", event.message);
        setMessages((prev) => [...prev, { role: "jarvis", text: event.message, time: Date.now() }]);
      } else if (event.type === "briefing") {
        notify("Jarvis — Daily Briefing", event.content.slice(0, 120));
        setMessages((prev) => [...prev, { role: "jarvis", text: event.content, time: Date.now() }]);
      } else if (event.type === "task_result") {
        notify("Jarvis — Task complete", event.goal.slice(0, 120));
        setMessages((prev) => [
          ...prev,
          { role: "jarvis", text: `Task complete: ${event.goal}\n\n${event.content}`, time: Date.now() },
        ]);
      } else if (event.type === "timer_set") {
        setTimers((prev) => [
          ...prev.filter((t) => t.id !== event.id),
          { id: event.id, label: event.label, endsAt: event.ends_at },
        ]);
      } else if (event.type === "timer_done") {
        notify("Jarvis — Timer", event.message);
        setTimers((prev) => prev.filter((t) => t.id !== event.id));
        setMessages((prev) => [...prev, { role: "jarvis", text: event.message, time: Date.now() }]);
      } else if (event.type === "timer_cancelled") {
        setTimers((prev) => prev.filter((t) => t.id !== event.id));
      }
    }

    // Milestone K — the server streams TTS as several "speak" chunks per reply.
    // The queue machine (lib/speakQueue.ts, unit-tested) owns ordering and
    // playback_done timing; this wiring supplies the socket and audio callbacks.
    const speakQueue = new SpeakQueue(
      () => deviceWsRef.current?.send(JSON.stringify({ type: "playback_done" })),
      (blob, onEnded) => {
        let audioEl: HTMLAudioElement | null = null;
        playWavBlob(blob, onEnded, (a) => (audioEl = a));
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
        };
      },
    );

    function handleDeviceMessage(msg: DeviceMessage) {
      if (
        msg.type === "reminder" || msg.type === "briefing" || msg.type === "task_result" ||
        msg.type === "timer_set" || msg.type === "timer_done" || msg.type === "timer_cancelled"
      ) {
        handleEvent(msg);
      } else if (msg.type === "state") {
        // The server sends state transitions whenever a mic is declared —
        // only reflect them in the HUD while the mic toggle is actually on.
        if (alwaysListeningRef.current) setVoiceState(msg.value);
      } else if (msg.type === "display") {
        // Server-side voice loop: the backend pushes both sides of the exchange.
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
      } else if (msg.type === "speak") {
        const bytes = Uint8Array.from(atob(msg.audio_b64), (c) => c.charCodeAt(0));
        speakQueue.push(new Blob([bytes], { type: "audio/wav" }));
      } else if (msg.type === "speak_done") {
        speakQueue.markDone();
      } else if (msg.type === "stop_playback") {
        speakQueue.stopPlayback();
      } else if (msg.type === "approval") {
        setPendingApproval({ id: msg.id, description: msg.description, via: "device" });
      } else if (msg.type === "error") {
        setMessages((prev) => [...prev, { role: "jarvis", text: msg.message, time: Date.now() }]);
      }
    }

    let ws: WebSocket | null = null;
    let retryTimer: number | null = null;
    let stopped = false;

    function connect() {
      ws = new WebSocket(`${apiBase().replace(/^http/, "ws")}/device?token=${token}`);
      // Capabilities are declared once up front — the always-listen toggle
      // just starts/stops streaming mic frames into this same socket.
      ws.onopen = () => {
        setConnected(true);
        ws?.send(JSON.stringify({ type: "hello", capabilities: ["mic", "speaker", "display"] }));
      };
      ws.onmessage = (e) => {
        try {
          handleDeviceMessage(JSON.parse(e.data) as DeviceMessage);
        } catch {
          // malformed message — skip
        }
      };
      // Reconnect on any drop (backend restart, network blip) — undelivered
      // events sit in the DB and are flushed on the next connect. The speak
      // queue resets so a stale reply's speak_done can't send a spurious
      // playback_done to the next connection.
      ws.onclose = () => {
        setConnected(false);
        deviceWsRef.current = null;
        speakQueue.reset();
        if (!stopped) retryTimer = window.setTimeout(connect, DEVICE_RECONNECT_MS);
      };
      deviceWsRef.current = ws;
    }
    connect();

    return () => {
      stopped = true;
      if (retryTimer !== null) clearTimeout(retryTimer);
      deviceWsRef.current = null;
      ws?.close();
    };
  }, [token]);

  function handleChatResponse(res: ChatResponse) {
    setSessionId(res.session_id);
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
          imageUrl: res.images?.length ? `data:image/png;base64,${res.images[0]}` : undefined,
        },
      ]);
    }
  }

  async function sendUserMessage(text: string, autoSpeak = false) {
    if (!token) return;
    const ac = new AbortController();
    abortRef.current = ac;
    setMessages((prev) => [
      ...prev,
      { role: "user", text, time: Date.now() },
      { role: "jarvis", text: "", time: Date.now() },
    ]);
    setLoading(true);

    try {
      let fullText = "";
      let toolsUsed: string[] = [];

      for await (const event of streamMessage(text, sessionId, token, ac.signal)) {
        if (event.type === "token") {
          fullText += event.text;
          setMessages((prev) => {
            const next = [...prev];
            next[next.length - 1] = { ...next[next.length - 1], text: fullText };
            return next;
          });
        } else if (event.type === "tool") {
          toolsUsed = [...toolsUsed, event.name];
        } else if (event.type === "approval") {
          setMessages((prev) => prev.slice(0, -1));
          setPendingApproval({ id: event.id, description: event.description, via: "http" });
        } else if (event.type === "done") {
          setSessionId(event.session_id);
          const doneImages = event.images;
          setMessages((prev) => {
            const next = [...prev];
            next[next.length - 1] = {
              ...next[next.length - 1],
              tools: event.tools_used,
              imageUrl: doneImages?.length ? `data:image/png;base64,${doneImages[0]}` : undefined,
            };
            return next;
          });
          if (autoSpeak && fullText) handleSpeak(fullText);
        } else if (event.type === "error") {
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
        setMessages((prev) => {
          const next = [...prev];
          next[next.length - 1] = { ...next[next.length - 1], text: CONN_ERROR };
          return next;
        });
      }
    } finally {
      abortRef.current = null;
      setLoading(false);
      inputRef.current?.focus();
    }
  }

  function handleStop() {
    abortRef.current?.abort();
  }

  // Esc interrupts the in-flight reply, same as the stop button (a no-op when
  // nothing is streaming — image sends and idle states have no controller).
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") abortRef.current?.abort();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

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
    if (loading || pendingApproval || queuedMsgs.length === 0) return;
    const next = queuedMsgs[0];
    setQueuedMsgs((q) => q.slice(1));
    // A queued built-in (Milestone AW) runs locally instead of being sent.
    if (runBuiltin(next)) return;
    sendUserMessage(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading, pendingApproval, queuedMsgs]);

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

  function handleInputKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (!slashOpen) return;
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
    if (!token) return;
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
      deviceWsRef.current?.send(JSON.stringify({ type: "approval_response", id, approved }));
      return;
    }
    setLoading(true);

    try {
      handleChatResponse(await approveAction(id, approved, token));
    } catch {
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
    if (deviceWsRef.current?.readyState !== WebSocket.OPEN) {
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
        // Read the ref per-frame so a socket reconnect is picked up seamlessly.
        const ws = deviceWsRef.current;
        if (ws?.readyState === WebSocket.OPEN) ws.send(int16.buffer);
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
    : (recording || voiceState === "awake") ? "listening"
    : "idle";

  if (!token) return null;

  return (
    <div className="flex flex-col h-full text-gray-100 font-hudmono">
      {/* Header */}
      <header className="holo-panel holo-brackets flex items-center justify-between px-4 py-3 shrink-0">
        <span className="font-orbitron holo-chroma holo-glitch text-base tracking-widest text-cyan-400">JARVIS</span>
        <div className="flex items-center gap-4">
          <button
            onClick={() => setShowHelp(true)}
            title="What can Jarvis do?"
            className="text-xs text-gray-500 hover:text-cyan-300 transition-colors uppercase tracking-wide cursor-pointer"
          >
            ? help
          </button>
          <Link
            href="/settings"
            className="text-xs text-gray-500 hover:text-cyan-300 transition-colors uppercase tracking-wide"
          >
            settings
          </Link>
          <button
            onClick={() => { localStorage.removeItem("token"); router.replace("/login"); }}
            className="text-xs text-gray-500 hover:text-cyan-300 transition-colors cursor-pointer uppercase tracking-wide"
          >
            sign out
          </button>
        </div>
      </header>

      {/* Milestone AQ — update-available banner */}
      {update?.available && !updateDismissed && (
        <div className="holo-panel holo-brackets mx-4 mt-2 px-3 py-2 flex items-center justify-between gap-3 shrink-0">
          <span className="text-xs text-cyan-200">
            <span className="text-cyan-400 uppercase tracking-wide">⬆ Update available</span>
            {" — "}Jarvis v{update.latest} is ready to install.
          </span>
          <span className="flex items-center gap-3 shrink-0">
            {update.url && (
              <a
                href={update.url}
                target="_blank"
                rel="noreferrer"
                className="text-xs text-cyan-300 hover:text-cyan-100 underline uppercase tracking-wide"
              >
                download
              </a>
            )}
            <button
              onClick={() => setUpdateDismissed(true)}
              aria-label="Dismiss update notice"
              className="text-xs text-gray-500 hover:text-cyan-300 transition-colors cursor-pointer"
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
        <div className="mx-4 mt-2 px-3 py-1.5 rounded-sm border border-amber-900/50 bg-amber-950/20 text-[11px] text-amber-300/90 flex items-center gap-2 shrink-0">
          <span>⚠</span> Jarvis has no AI brain yet — nothing will answer until one is set up.
          <Link href="/settings" className="text-amber-200 underline hover:text-amber-100">
            Set one up in Settings
          </Link>
        </div>
      )}

      {/* Milestone AC follow-up — calm connection status instead of scary errors */}
      {!connected && (
        <div className="mx-4 mt-2 px-3 py-1.5 rounded-sm border border-amber-900/50 bg-amber-950/20 text-[11px] text-amber-300/90 flex items-center gap-2 shrink-0">
          <span className="hud-blink">⟳</span> Connecting to Jarvis…
        </div>
      )}

      {/* Main — hologram centered behind the messages */}
      <div className="flex-1 relative overflow-hidden">

        <div className="absolute inset-0 flex items-center justify-center pointer-events-none opacity-60">
          <div className="holo-projector holo-float">
            <div className="rounded-full orb-glow">
              <JarvisOrb state={orbState} analyser={orbAnalyser} size={380} />
            </div>
          </div>
        </div>

        <div className="relative h-full overflow-y-auto px-4 py-4 space-y-3">
          {messages.length === 0 && (
            <div className="mt-16 flex flex-col items-center gap-4">
              <p className="text-center text-cyan-800 text-sm uppercase tracking-[0.25em]">
                Awaiting input, sir.<span className="hud-blink text-cyan-500">▌</span>
              </p>
              <div className="flex flex-wrap justify-center gap-2 max-w-md">
                {SUGGESTIONS.map((s) => (
                  <button
                    key={s}
                    onClick={() => sendUserMessage(s)}
                    disabled={loading || !!pendingApproval}
                    className="text-[11px] text-cyan-300 bg-cyan-950/40 border border-cyan-900/50 rounded-full px-3 py-1.5 hover:bg-cyan-900/40 hover:text-cyan-100 transition-colors cursor-pointer disabled:opacity-40"
                  >
                    {s}
                  </button>
                ))}
              </div>
              <button
                onClick={() => setShowHelp(true)}
                className="text-[10px] text-cyan-700 hover:text-cyan-400 underline uppercase tracking-wider cursor-pointer"
              >
                see everything Jarvis can do
              </button>
            </div>
          )}
          {messages.map((msg, i) => {
            // Streaming placeholder — don't render an empty holo panel before the first token.
            if (msg.role === "jarvis" && !msg.text && !msg.imageUrl) return null;
            return (
            <div key={i} className={`msg-in flex items-end gap-1.5 ${msg.role === "user" ? "justify-end" : "justify-start"}`}>
              <div className={`max-w-[75%] flex flex-col ${msg.role === "user" ? "items-end" : "items-start"}`}>
                <div
                  className={`rounded-sm px-4 py-2.5 text-sm whitespace-pre-wrap leading-relaxed ${
                    msg.role === "user"
                      ? "bg-cyan-500/15 border border-cyan-400/40 text-cyan-50 shadow-[0_0_12px_rgba(56,189,248,0.1)]"
                      : "holo-panel holo-brackets text-cyan-50/95"
                  }`}
                >
                  {msg.imageUrl && (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={msg.imageUrl} alt="Attached" className="rounded-sm mb-1.5 max-h-48 object-contain" />
                  )}
                  {msg.text}
                </div>
                <div className="flex items-center gap-2 mt-1 px-1">
                  <span className="text-[10px] text-cyan-800 uppercase tracking-wider">
                    {msg.role === "user" ? "You" : "Jarvis"} // {formatTime(msg.time)}
                  </span>
                  {msg.tools && msg.tools.length > 0 && (
                    <span className="flex gap-1">
                      {msg.tools.map((tool, j) => (
                        <span
                          key={j}
                          className="text-[10px] text-cyan-500/80 bg-cyan-950/50 border border-cyan-900/40 rounded px-1.5 py-0.5"
                        >
                          ⚙ {tool}
                        </span>
                      ))}
                    </span>
                  )}
                </div>
              </div>
              {msg.role === "jarvis" && (
                <button
                  onClick={() => handleSpeak(msg.text)}
                  className="text-xs text-gray-500 hover:text-cyan-300 transition-colors cursor-pointer shrink-0 pb-1.5"
                >
                  play
                </button>
              )}
            </div>
            );
          })}
          {loading && (
            <div className="msg-in flex justify-start">
              <div className="holo-panel holo-brackets rounded-sm px-4 py-2.5 flex items-center gap-3">
                <span className="text-[10px] text-cyan-500 uppercase tracking-[0.25em]">Processing</span>
                <span className="hud-loader block w-20 h-[3px]" />
                {abortRef.current && (
                  <button
                    onClick={handleStop}
                    title="Stop the reply (Esc)"
                    className="text-[10px] text-gray-500 hover:text-amber-300 transition-colors uppercase tracking-wider cursor-pointer"
                  >
                    stop · esc
                  </button>
                )}
              </div>
            </div>
          )}
          {pendingApproval && (
            <div className="msg-in flex justify-start">
              <div className="holo-panel-amber holo-brackets holo-brackets-amber hazard-top max-w-[75%] rounded-sm px-4 py-3 text-sm">
                <p className="text-[10px] text-amber-500 uppercase tracking-[0.25em] mb-1.5">⚠ Authorization required</p>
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
                    className="bg-amber-600/80 hover:bg-amber-500/80 border border-amber-400/50 disabled:opacity-40 rounded-sm px-3 py-1.5 text-xs font-medium text-white transition-colors cursor-pointer uppercase tracking-wide"
                  >
                    Approve
                  </button>
                  <button
                    onClick={() => handleApproval(false)}
                    disabled={loading}
                    className="bg-gray-800/80 hover:bg-gray-700/80 border border-gray-600/50 disabled:opacity-40 rounded-sm px-3 py-1.5 text-xs font-medium text-gray-200 transition-colors cursor-pointer uppercase tracking-wide"
                  >
                    Deny
                  </button>
                </div>
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>

      </div>{/* end main row */}

      {/* Voice console */}
      <div className="holo-panel holo-brackets mx-4 mb-2 px-3 py-2 flex items-center gap-3 shrink-0">
        <button
          type="button"
          onClick={handleMicClick}
          disabled={loading || !!pendingApproval}
          title={recording ? "Stop recording" : "Push to talk"}
          aria-label={recording ? "Stop recording" : "Push to talk"}
          className={`rounded-sm border p-2 transition-colors cursor-pointer disabled:opacity-40 ${
            recording
              ? "bg-red-600/80 hover:bg-red-500/80 border-red-400/50 text-white"
              : "bg-cyan-950/40 hover:bg-cyan-900/40 border-cyan-900/50 text-cyan-300"
          }`}
        >
          <MicIcon />
        </button>
        <button
          type="button"
          onClick={handleToggleAlwaysListening}
          title={alwaysListening ? "Stop always-listening mode" : "Start always-listening mode"}
          aria-label={alwaysListening ? "Stop always-listening mode" : "Start always-listening mode"}
          className={`rounded-sm border p-2 transition-colors cursor-pointer ${
            alwaysListening
              ? "bg-amber-600/80 hover:bg-amber-500/80 border-amber-400/50 text-white"
              : "bg-cyan-950/40 hover:bg-cyan-900/40 border-cyan-900/50 text-cyan-300"
          }`}
        >
          <EarIcon />
        </button>
        <input
          ref={fileInputRef}
          type="file"
          accept="image/*"
          className="hidden"
          onChange={(e) => setAttachedImage(e.target.files?.[0] ?? null)}
        />
        <button
          type="button"
          onClick={() => fileInputRef.current?.click()}
          disabled={loading || !!pendingApproval}
          title="Attach image"
          aria-label="Attach image"
          className="rounded-sm border p-2 transition-colors cursor-pointer disabled:opacity-40 bg-cyan-950/40 hover:bg-cyan-900/40 border-cyan-900/50 text-cyan-300"
        >
          <ImageIcon />
        </button>
        <div className="flex items-center gap-2 min-w-0">
          <span className={`w-2 h-2 rounded-full shrink-0 ${VOICE_DOT_CLASS[alwaysListening ? voiceState : "idle"]}`} />
          <span className="text-xs text-gray-500 truncate">
            {alwaysListening ? VOICE_STATE_LABEL[voiceState] : "Push-to-talk or Always Listen"}
          </span>
        </div>
      </div>

      {/* Milestone Y — active timer countdown pills */}
      {timers.length > 0 && (
        <div className="mx-4 mb-2 flex flex-wrap items-center gap-2 shrink-0">
          {timers.map((t) => {
            const remaining = Math.max(
              0,
              Math.floor((new Date(t.endsAt).getTime() - Date.now()) / 1000)
            );
            const mm = Math.floor(remaining / 60);
            const ss = String(remaining % 60).padStart(2, "0");
            return (
              <span
                key={t.id}
                className="inline-flex items-center gap-1.5 rounded-full border border-cyan-700/60 bg-cyan-950/40 px-3 py-1 text-xs text-cyan-200 shadow-[0_0_8px_rgba(56,189,248,0.15)]"
              >
                <span className="text-cyan-400">⏱</span>
                {t.label && <span>{t.label}</span>}
                <span className="tabular-nums">{mm}:{ss}</span>
              </span>
            );
          })}
        </div>
      )}

      {/* Milestone AU — type-ahead queue chips: tap to pull one back into the input */}
      {queuedMsgs.length > 0 && (
        <div className="mx-4 mb-2 flex flex-wrap items-center gap-2 shrink-0">
          <span className="text-[10px] text-cyan-800 uppercase tracking-wider">queued</span>
          {queuedMsgs.map((q, i) => (
            <button
              key={`${i}-${q}`}
              onClick={() => reclaimQueued(i)}
              title="Tap to edit — moves it back into the input"
              className="max-w-[240px] truncate text-[11px] text-cyan-300 bg-cyan-950/40 border border-cyan-900/50 rounded-full px-3 py-1 hover:bg-cyan-900/40 hover:text-cyan-100 transition-colors cursor-pointer"
            >
              {q}
            </button>
          ))}
        </div>
      )}

      {/* Attached image preview */}
      {attachedImagePreviewUrl && (
        <div className="mx-4 mb-2 flex items-center gap-2 shrink-0">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={attachedImagePreviewUrl}
            alt="Attached preview"
            className="h-12 w-12 rounded-lg object-cover border border-cyan-900/40"
          />
          <button
            type="button"
            onClick={() => {
              setAttachedImage(null);
              if (fileInputRef.current) fileInputRef.current.value = "";
            }}
            className="text-xs text-gray-500 hover:text-cyan-300 transition-colors cursor-pointer"
          >
            remove
          </button>
        </div>
      )}

      {/* Milestone AW — slash-command menu: filtered as you type, ↑/↓ to move,
          Tab/Enter to complete, Esc to dismiss */}
      {slashOpen && (
        <div className="mx-4 mb-2 shrink-0 border border-cyan-900/50 bg-cyan-950/40 rounded-sm overflow-hidden">
          {slashMatches.map((c, i) => (
            <button
              key={c.name}
              type="button"
              onMouseDown={(e) => {
                e.preventDefault(); // keep focus in the input
                completeSlash(c.name);
              }}
              className={`w-full flex items-baseline gap-2 px-3 py-1.5 text-left text-xs transition-colors cursor-pointer ${
                i === slashIndex ? "bg-cyan-900/50 text-cyan-100" : "text-cyan-300 hover:bg-cyan-900/30"
              }`}
            >
              <span className="font-medium shrink-0">/{c.name}</span>
              <span className="text-cyan-700 truncate">{c.description}</span>
              {c.kind === "skill" && (
                <span className="ml-auto shrink-0 text-[10px] text-cyan-600 uppercase tracking-wider">skill</span>
              )}
            </button>
          ))}
        </div>
      )}

      {/* Input */}
      <form
        onSubmit={handleSubmit}
        className="flex gap-2 px-4 py-3 border-t border-cyan-900/30 shrink-0"
      >
        <input
          ref={inputRef}
          value={input}
          onChange={(e) => {
            setInput(e.target.value);
            setSlashDismissed(false);
          }}
          onKeyDown={handleInputKeyDown}
          placeholder={
            recording
              ? "Listening..."
              : loading || pendingApproval
                ? "Type ahead — Enter queues it..."
                : "Message Jarvis..."
          }
          className="flex-1 bg-cyan-950/25 border border-cyan-900/50 rounded-sm px-4 py-2.5 text-sm text-cyan-100 outline-none focus:border-cyan-400/70 focus:shadow-[0_0_12px_rgba(56,189,248,0.25)] placeholder-cyan-800 disabled:opacity-50 transition-all"
        />
        <button
          type="submit"
          disabled={!input.trim() && !attachedImage}
          title={loading || pendingApproval ? "Queue message" : "Send"}
          aria-label={loading || pendingApproval ? "Queue message" : "Send"}
          className="bg-cyan-500/20 hover:bg-cyan-400/30 border border-cyan-300/60 shadow-[0_0_14px_rgba(56,189,248,0.25)] disabled:opacity-40 rounded-sm px-4 py-2.5 text-cyan-100 transition-colors cursor-pointer"
        >
          <SendIcon />
        </button>
      </form>

      {/* "What can Jarvis do?" panel — capability discovery for new users */}
      {showHelp && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
          onClick={() => setShowHelp(false)}
        >
          <div
            className="holo-panel holo-brackets max-w-lg w-full max-h-[80vh] overflow-y-auto p-5 space-y-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <h2 className="font-orbitron text-cyan-400 tracking-widest text-sm">WHAT JARVIS CAN DO</h2>
              <button
                onClick={() => setShowHelp(false)}
                aria-label="Close"
                className="text-gray-500 hover:text-cyan-300 transition-colors cursor-pointer"
              >
                ✕
              </button>
            </div>
            <p className="text-xs text-cyan-700">Tap an example to try it — or just talk to Jarvis naturally.</p>
            <div className="space-y-3">
              {HELP_CATEGORIES.map((cat) => (
                <div key={cat.title} className="space-y-1.5">
                  <p className="text-[10px] text-cyan-500 uppercase tracking-wider">
                    {cat.title}
                    {cat.configured && setupStatus !== null && !cat.configured(setupStatus) && (
                      <Link href="/settings" className="ml-2 normal-case text-amber-400/80 hover:text-amber-300 underline">
                        · needs setup
                      </Link>
                    )}
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {cat.examples.map((ex) => (
                      <button
                        key={ex}
                        onClick={() => { setShowHelp(false); sendUserMessage(ex); }}
                        disabled={loading || !!pendingApproval}
                        className="text-[11px] text-cyan-200 bg-cyan-950/40 border border-cyan-900/50 rounded-sm px-2 py-1 hover:bg-cyan-900/40 transition-colors cursor-pointer disabled:opacity-40"
                      >
                        {ex}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
            <p className="text-[10px] text-cyan-800">
              Also: voice (say “hey jarvis” once voice is set up), image questions (attach a photo), and more in Settings.
              For anything that changes your computer or sends something, Jarvis asks for your approval first.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
