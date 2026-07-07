"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { apiBase, approveAction, ChatResponse, getDueBriefings, getDueReminders, streamMessage, sendMessageWithImage, synthesizeSpeech, transcribeAudio } from "@/lib/api";
import JarvisOrb from "@/app/components/JarvisOrb";

const REMINDER_POLL_MS = 30000;
const DEFAULT_IMAGE_PROMPT = "What's in this image?";

type Message = { role: "user" | "jarvis"; text: string; time: number; tools?: string[]; imageUrl?: string };
type PendingApproval = { id: string; description: string };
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

// Decorative scrolling telemetry — deterministic values so SSR and client agree.
const TELEMETRY_LINES = Array.from({ length: 14 }, (_, i) => {
  const hex = (((i + 3) * 2654435761) % 0xffff).toString(16).padStart(4, "0").toUpperCase();
  const val = ((((i * 7919) % 900) / 10) + 10).toFixed(1);
  return `0x${hex} · ${val} ▸ OK`;
});

function formatTime(ms: number): string {
  return new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function HudRow({ label, value, color }: { label: string; value: string; color: "cyan" | "amber" | "green" }) {
  const cls = color === "amber" ? "text-amber-400" : color === "green" ? "text-emerald-400" : "text-cyan-400";
  return (
    <div className="flex justify-between items-center">
      <span className="text-gray-500">{label}</span>
      <span className={`${cls} font-medium`}>{value}</span>
    </div>
  );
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
  const [clock, setClock] = useState("--:--:--");

  useEffect(() => {
    const tick = () => setClock(new Date().toLocaleTimeString([], { hour12: false }));
    tick();
    const interval = setInterval(tick, 1000);
    return () => clearInterval(interval);
  }, []);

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
  const wsRef = useRef<WebSocket | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const micStreamRef = useRef<MediaStream | null>(null);
  const handleWakeTranscriptRef = useRef<(text: string) => void>(() => {});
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
    if (typeof Notification !== "undefined" && Notification.permission === "default") {
      Notification.requestPermission();
    }

    async function pollReminders() {
      try {
        const due = await getDueReminders(token!);
        for (const reminder of due) {
          if (typeof Notification !== "undefined" && Notification.permission === "granted") {
            new Notification("Jarvis", { body: reminder.message });
          }
          setMessages((prev) => [...prev, { role: "jarvis", text: reminder.message, time: Date.now() }]);
        }
        const briefings = await getDueBriefings(token!);
        for (const briefing of briefings) {
          if (typeof Notification !== "undefined" && Notification.permission === "granted") {
            new Notification("Jarvis — Daily Briefing", { body: briefing.content.slice(0, 120) });
          }
          setMessages((prev) => [...prev, { role: "jarvis", text: briefing.content, time: Date.now() }]);
        }
      } catch {
        // Silently skip — a failed poll just means we'll catch up next interval.
      }
    }

    const interval = setInterval(pollReminders, REMINDER_POLL_MS);
    return () => clearInterval(interval);
  }, [token]);

  function handleChatResponse(res: ChatResponse) {
    setSessionId(res.session_id);
    if (res.approval_id) {
      setPendingApproval({ id: res.approval_id, description: res.approval_description ?? "" });
    } else {
      setMessages((prev) => [
        ...prev,
        { role: "jarvis", text: res.response, time: Date.now(), tools: res.tools_used },
      ]);
    }
  }

  async function sendUserMessage(text: string, autoSpeak = false) {
    if (!token) return;
    setMessages((prev) => [
      ...prev,
      { role: "user", text, time: Date.now() },
      { role: "jarvis", text: "", time: Date.now() },
    ]);
    setLoading(true);

    try {
      let fullText = "";
      let toolsUsed: string[] = [];

      for await (const event of streamMessage(text, sessionId, token)) {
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
          setPendingApproval({ id: event.id, description: event.description });
        } else if (event.type === "done") {
          setSessionId(event.session_id);
          setMessages((prev) => {
            const next = [...prev];
            next[next.length - 1] = { ...next[next.length - 1], tools: event.tools_used };
            return next;
          });
          if (autoSpeak && fullText) handleSpeak(fullText);
        } else if (event.type === "error") {
          setMessages((prev) => {
            const next = [...prev];
            next[next.length - 1] = { ...next[next.length - 1], text: "Error — is the backend running?" };
            return next;
          });
        }
      }
    } catch {
      setMessages((prev) => {
        const next = [...prev];
        next[next.length - 1] = { ...next[next.length - 1], text: "Error — is the backend running?" };
        return next;
      });
    } finally {
      setLoading(false);
      inputRef.current?.focus();
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if ((!text && !attachedImage) || !token || loading || pendingApproval) return;

    setInput("");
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
        { role: "jarvis", text: "Error — is the backend running?", time: Date.now() },
      ]);
    } finally {
      setLoading(false);
      inputRef.current?.focus();
    }
  }

  function handleWakeTranscript(text: string) {
    if (!text.trim() || !token || loading || pendingApproval) return;
    sendUserMessage(text.trim(), true);
  }

  useEffect(() => {
    handleWakeTranscriptRef.current = handleWakeTranscript;
  });

  async function handleApproval(approved: boolean) {
    if (!token || !pendingApproval) return;
    const id = pendingApproval.id;
    setPendingApproval(null);
    setLoading(true);

    try {
      handleChatResponse(await approveAction(id, approved, token));
    } catch {
      setMessages((prev) => [
        ...prev,
        { role: "jarvis", text: "Error — is the backend running?", time: Date.now() },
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
            { role: "jarvis", text: "Error transcribing audio — is the backend running?", time: Date.now() },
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

  async function handleSpeak(text: string) {
    if (!token) return;
    try {
      const blob = await synthesizeSpeech(text, token);
      const url  = URL.createObjectURL(blob);
      const audio = new Audio(url);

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
      };
      await audio.play();
    } catch {
      setOrbAnalyser(null);
      setMessages((prev) => [
        ...prev,
        { role: "jarvis", text: "Error generating speech.", time: Date.now() },
      ]);
    }
  }

  function stopAlwaysListening() {
    wsRef.current?.close();
    wsRef.current = null;
    audioContextRef.current?.close();
    audioContextRef.current = null;
    micStreamRef.current?.getTracks().forEach((t) => t.stop());
    micStreamRef.current = null;
    setAlwaysListening(false);
    setVoiceState("idle");
  }

  async function startAlwaysListening() {
    if (!token) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      micStreamRef.current = stream;

      const audioContext = new AudioContext({ sampleRate: 16000 });
      audioContextRef.current = audioContext;
      await audioContext.audioWorklet.addModule("/pcm-worklet.js");

      const wsUrl = `${apiBase().replace(/^http/, "ws")}/voice/listen?token=${token}`;
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      ws.onmessage = (event) => {
        const msg = JSON.parse(event.data);
        if (msg.type === "state") {
          setVoiceState(msg.value);
        } else if (msg.type === "transcript") {
          handleWakeTranscriptRef.current(msg.text);
        }
      };
      ws.onclose = () => stopAlwaysListening();
      ws.onerror = () => stopAlwaysListening();

      const source = audioContext.createMediaStreamSource(stream);
      const workletNode = new AudioWorkletNode(audioContext, "pcm-worklet");
      workletNode.port.onmessage = (e: MessageEvent<Float32Array>) => {
        const float32 = e.data;
        const int16 = new Int16Array(float32.length);
        for (let i = 0; i < float32.length; i++) {
          const s = Math.max(-1, Math.min(1, float32[i]));
          int16[i] = s < 0 ? s * 32768 : s * 32767;
        }
        if (ws.readyState === WebSocket.OPEN) ws.send(int16.buffer);
      };
      source.connect(workletNode);

      setAlwaysListening(true);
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
        <span className="flex items-baseline gap-3">
          <span className="font-orbitron holo-chroma holo-glitch text-base tracking-widest text-cyan-400">JARVIS</span>
          <span className="text-[10px] text-cyan-800 tracking-[0.25em] uppercase hidden sm:inline">MK VII // holographic interface</span>
        </span>
        <button
          onClick={() => { localStorage.removeItem("token"); router.replace("/login"); }}
          className="text-xs text-gray-500 hover:text-cyan-300 transition-colors cursor-pointer uppercase tracking-wide"
        >
          sign out
        </button>
      </header>

      {/* Main — two columns */}
      <div className="flex-1 flex overflow-hidden">

        {/* Left: orb + HUD readouts */}
        <div className="hidden sm:flex flex-col items-center justify-start pt-6 pb-4 px-3 w-[220px] shrink-0 border-r border-cyan-900/30 gap-4">
          <div className="holo-projector holo-float mb-8">
            <div className={`rounded-full ${orbState === "idle" ? "orb-glow-idle" : "orb-glow-active"}`}>
              <JarvisOrb state={orbState} analyser={orbAnalyser} size={180} />
            </div>
          </div>
          <div className="w-full font-hudmono text-[10px] tracking-wide space-y-1.5 px-1">
            <HudRow label="SYSTEM"      value="ONLINE"  color="cyan" />
            <HudRow label="NEURAL LINK" value="ACTIVE"  color="cyan" />
            <HudRow label="NETWORK"     value="SECURE"  color="cyan" />
            <HudRow label="AUDIO"       value="READY"   color="cyan" />
            <HudRow label="TIME"        value={clock}   color="cyan" />
            <div className="pt-1 space-y-1.5">
              <div className="flex items-center gap-2">
                <span className="text-gray-500 w-8 shrink-0">CORE</span>
                <span className="flex-1 h-[3px] bg-cyan-950/60 overflow-hidden">
                  <span className="hud-meter-a block h-full bg-cyan-400/70" />
                </span>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-gray-500 w-8 shrink-0">PWR</span>
                <span className="flex-1 h-[3px] bg-cyan-950/60 overflow-hidden">
                  <span className="hud-meter-b block h-full bg-cyan-400/70" />
                </span>
              </div>
            </div>
            <div className="border-t border-cyan-900/40 pt-1.5">
              <HudRow
                label="STATUS"
                value={
                  orbState === "thinking"  ? "PROCESSING"
                  : orbState === "speaking"  ? "TRANSMITTING"
                  : orbState === "listening" ? "LISTENING"
                  : "NOMINAL"
                }
                color={orbState === "idle" ? "green" : "amber"}
              />
            </div>
            <div className="border-t border-cyan-900/40 pt-1.5">
              <p className="text-gray-500 mb-1">TELEMETRY</p>
              <div className="h-16 overflow-hidden">
                <div className="telemetry-scroll space-y-0.5 text-cyan-700/80">
                  {[...TELEMETRY_LINES, ...TELEMETRY_LINES].map((line, i) => (
                    <div key={i}>{line}</div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Right: messages */}
        <div className="flex-1 overflow-y-auto px-4 py-4 space-y-3">
          {messages.length === 0 && (
            <p className="text-center text-cyan-800 text-sm mt-20 uppercase tracking-[0.25em]">
              Awaiting input, sir.<span className="hud-blink text-cyan-500">▌</span>
            </p>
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

      {/* Input */}
      <form
        onSubmit={handleSubmit}
        className="flex gap-2 px-4 py-3 border-t border-cyan-900/30 shrink-0"
      >
        <input
          ref={inputRef}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={recording ? "Listening..." : "Message Jarvis..."}
          disabled={loading || !!pendingApproval}
          className="flex-1 bg-cyan-950/25 border border-cyan-900/50 rounded-sm px-4 py-2.5 text-sm text-cyan-100 outline-none focus:border-cyan-400/70 focus:shadow-[0_0_12px_rgba(56,189,248,0.25)] placeholder-cyan-800 disabled:opacity-50 transition-all"
        />
        <button
          type="submit"
          disabled={loading || !!pendingApproval || (!input.trim() && !attachedImage)}
          title="Send"
          aria-label="Send"
          className="bg-cyan-500/20 hover:bg-cyan-400/30 border border-cyan-300/60 shadow-[0_0_14px_rgba(56,189,248,0.25)] disabled:opacity-40 rounded-sm px-4 py-2.5 text-cyan-100 transition-colors cursor-pointer"
        >
          <SendIcon />
        </button>
      </form>
    </div>
  );
}
