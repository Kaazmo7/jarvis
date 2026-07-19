// The /device WebSocket lifecycle, extracted from page.tsx (the Milestone Q
// pattern: protocol logic in a plain TS module with injectable construction,
// so the reconnect/dispatch invariants are unit-testable without a browser).
// The component supplies narrow callbacks and keeps all React state to itself.

import type { DeviceMessage, JarvisEvent } from "@/lib/api";

// The subset of WebSocket this module touches — tests drive a fake.
export type SocketLike = {
  send(data: string | ArrayBufferLike): void;
  close(): void;
  readyState: number;
  onopen: (() => void) | null;
  onmessage: ((e: { data: string }) => void) | null;
  onclose: (() => void) | null;
};

const OPEN = 1; // WebSocket.OPEN — not referenced via the global so node tests run

export type DeviceSocketHandlers = {
  // Typed deliverables (reminders, briefings, task results, timers, activity).
  onEvent: (event: JarvisEvent) => void;
  onState: (value: "listening" | "awake" | "processing") => void;
  onDisplay: (msg: Extract<DeviceMessage, { type: "display" }>) => void;
  onSpeak: (audio: Blob) => void;
  onSpeakDone: () => void;
  onStopPlayback: () => void;
  onApproval: (id: string, description: string) => void;
  onError: (message: string) => void;
  onOpen: () => void;
  // Fires on every drop, before any reconnect is scheduled — the component
  // resets the speak queue here so a stale reply's speak_done can't send a
  // spurious playback_done into the next connection.
  onClose: () => void;
};

export type DeviceSocket = {
  // Delivers only on an open socket; returns whether it was delivered.
  send: (data: string | ArrayBufferLike) => boolean;
  isOpen: () => boolean;
  stop: () => void;
};

const _EVENT_TYPES: ReadonlySet<string> = new Set([
  "reminder", "briefing", "task_result", "timer_set", "timer_done",
  "timer_cancelled", "activity_created", "task_started",
]);

export function startDeviceSocket({
  url,
  capabilities,
  handlers,
  reconnectMs,
  makeSocket = (u) => new WebSocket(u) as unknown as SocketLike,
  schedule = (fn, ms) => window.setTimeout(fn, ms),
  cancel = (id) => window.clearTimeout(id),
}: {
  url: string;
  capabilities: string[];
  handlers: DeviceSocketHandlers;
  reconnectMs: number;
  makeSocket?: (url: string) => SocketLike;
  schedule?: (fn: () => void, ms: number) => number;
  cancel?: (id: number) => void;
}): DeviceSocket {
  let socket: SocketLike | null = null;
  let retryTimer: number | null = null;
  let stopped = false;

  function dispatch(msg: DeviceMessage) {
    if (_EVENT_TYPES.has(msg.type)) {
      handlers.onEvent(msg as JarvisEvent);
    } else if (msg.type === "state") {
      handlers.onState(msg.value);
    } else if (msg.type === "display") {
      handlers.onDisplay(msg);
    } else if (msg.type === "speak") {
      const bytes = Uint8Array.from(atob(msg.audio_b64), (c) => c.charCodeAt(0));
      handlers.onSpeak(new Blob([bytes], { type: "audio/wav" }));
    } else if (msg.type === "speak_done") {
      handlers.onSpeakDone();
    } else if (msg.type === "stop_playback") {
      handlers.onStopPlayback();
    } else if (msg.type === "approval") {
      handlers.onApproval(msg.id, msg.description);
    } else if (msg.type === "error") {
      handlers.onError(msg.message);
    }
  }

  function connect() {
    const ws = makeSocket(url);
    socket = ws;
    ws.onopen = () => {
      // Capabilities are declared once up front — mic streaming just sends
      // frames into this same socket while the toggle is on.
      ws.send(JSON.stringify({ type: "hello", capabilities }));
      handlers.onOpen();
    };
    ws.onmessage = (e) => {
      try {
        dispatch(JSON.parse(e.data) as DeviceMessage);
      } catch {
        // malformed message — skip
      }
    };
    // Reconnect on any drop (backend restart, network blip) — undelivered
    // events sit in the DB and are flushed on the next connect.
    ws.onclose = () => {
      socket = null;
      handlers.onClose();
      if (!stopped) retryTimer = schedule(connect, reconnectMs);
    };
  }
  connect();

  return {
    send: (data) => {
      if (socket?.readyState !== OPEN) return false;
      socket.send(data);
      return true;
    },
    isOpen: () => socket?.readyState === OPEN,
    stop: () => {
      stopped = true;
      if (retryTimer !== null) cancel(retryTimer);
      const ws = socket;
      socket = null;
      ws?.close();
    },
  };
}
