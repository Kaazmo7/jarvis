export function apiBase(): string {
  if (process.env.NEXT_PUBLIC_API_URL) return process.env.NEXT_PUBLIC_API_URL;
  if (typeof window !== "undefined") {
    // next dev / Electron serve the frontend on :3000 with the API on :8000;
    // everywhere else (FastAPI-served, tailscale serve) it's same-origin.
    if (window.location.port === "3000") return `${window.location.protocol}//${window.location.hostname}:8000`;
    return window.location.origin;
  }
  return "http://localhost:8000";
}

export async function login(username: string, password: string, totp?: string): Promise<string> {
  const form = new FormData();
  form.append("username", username);
  form.append("password", password);
  if (totp) form.append("totp", totp);
  const res = await fetch(`${apiBase()}/auth/login`, { method: "POST", body: form });
  if (!res.ok) throw new Error("Login failed");
  const { access_token } = await res.json();
  return access_token;
}

export type ChatResponse = {
  response: string;
  session_id: string;
  approval_id?: string | null;
  approval_description?: string | null;
  tools_used?: string[];
  tool_details?: string[];
  images?: string[];
};

function handleUnauthorized(res: Response) {
  if (res.status === 401) {
    localStorage.removeItem("token");
    window.location.href = "/login";
    throw new Error("Unauthorized");
  }
}

async function postJson(path: string, body: object, token: string): Promise<ChatResponse> {
  const res = await fetch(`${apiBase()}${path}`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Request failed");
  return res.json();
}

export async function sendMessage(
  message: string,
  sessionId: string | null,
  token: string
): Promise<ChatResponse> {
  return postJson("/chat", { message, session_id: sessionId }, token);
}

export async function approveAction(
  approvalId: string,
  approved: boolean,
  token: string
): Promise<ChatResponse> {
  return postJson("/chat/approve", { approval_id: approvalId, approved }, token);
}

export async function sendMessageWithImage(
  message: string,
  sessionId: string | null,
  image: File,
  token: string
): Promise<ChatResponse> {
  const form = new FormData();
  form.append("message", message);
  if (sessionId) form.append("session_id", sessionId);
  form.append("image", image);
  const res = await fetch(`${apiBase()}/chat/image`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: form,
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Request failed");
  return res.json();
}

export async function transcribeAudio(blob: Blob, token: string): Promise<string> {
  const form = new FormData();
  form.append("file", blob, "recording.webm");
  const res = await fetch(`${apiBase()}/voice/transcribe`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: form,
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Transcription failed");
  const { text } = await res.json();
  return text;
}

export async function synthesizeSpeech(text: string, token: string): Promise<Blob> {
  const res = await fetch(`${apiBase()}/voice/speak`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Speech synthesis failed");
  return res.blob();
}

export async function stopLocalVoice(token: string): Promise<boolean> {
  const res = await fetch(`${apiBase()}/voice/stop`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Could not stop local voice");
  return Boolean((await res.json()).stopped);
}

export type StreamEvent =
  | { type: "token"; text: string }
  | { type: "tool_start"; name: string; detail?: string }
  | { type: "tool"; name: string; detail?: string }
  | { type: "approval"; id: string; description: string }
  | { type: "done"; session_id: string; tools_used: string[]; tool_details?: string[]; images?: string[] }
  | { type: "error"; message: string; session_id: string };

async function* streamEvents(
  path: string,
  payload: object,
  token: string,
  signal?: AbortSignal
): AsyncGenerator<StreamEvent> {
  const res = await fetch(`${apiBase()}${path}`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
    signal,
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Stream request failed");

  const reader = res.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";

    for (const line of lines) {
      if (line.startsWith("data: ")) {
        try {
          yield JSON.parse(line.slice(6)) as StreamEvent;
        } catch {
          // malformed SSE line — skip
        }
      }
    }
  }
}

export function streamMessage(
  message: string,
  sessionId: string | null,
  token: string,
  signal?: AbortSignal
): AsyncGenerator<StreamEvent> {
  return streamEvents("/chat/stream", { message, session_id: sessionId }, token, signal);
}

// Milestone BG — regenerate a reply as a sibling branch. messageId may be the
// assistant message to redo or its user message; the original reply survives.
export function streamRetry(messageId: number, token: string, signal?: AbortSignal): AsyncGenerator<StreamEvent> {
  return streamEvents("/chat/retry", { message_id: messageId }, token, signal);
}

// Milestone BG — edit-and-resend: the new text forks the conversation at the
// edited user message; the original message and its replies survive as a branch.
export function streamEdit(
  messageId: number,
  message: string,
  token: string,
  signal?: AbortSignal
): AsyncGenerator<StreamEvent> {
  return streamEvents("/chat/edit", { message_id: messageId, message }, token, signal);
}

// Milestone BG — switch the transcript to the branch containing messageId and
// get back the new active path.
export async function switchBranch(
  messageId: number,
  token: string
): Promise<{ session_id: string; messages: HistoryMessage[] }> {
  const res = await fetch(`${apiBase()}/chat/branch`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ message_id: messageId }),
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Branch switch failed");
  return res.json();
}

// Recent turns of one session, persisted server-side — the chat page hydrates
// its transcript from this on load (so navigation/refresh doesn't blank the
// conversation) and on click-to-resume (Milestone BA). Milestone BG adds id and
// siblings (every message id sharing this one's parent, self included) so the
// UI can offer retry/edit/branch controls.
export type HistoryMessage = {
  id: number;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  siblings: number[];
  // Optional: an older backend (pre-tool-call-visibility) omits this field.
  tools_used?: string[];
};

export async function getChatHistory(token: string, limit = 50, sessionId?: string | null): Promise<HistoryMessage[]> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (sessionId) params.set("session_id", sessionId);
  const { messages } = await (await getAuthed(`/chat/history?${params}`, token)).json();
  return messages;
}

// Milestone BA — the sidebar Recent list: sessions by last activity.
export type SessionInfo = { id: string; title: string; updated_at: string };

export async function getSessions(token: string): Promise<SessionInfo[]> {
  const { sessions } = await (await getAuthed("/sessions", token)).json();
  return sessions;
}

// Milestone BE — conversation management: search, rename, delete.
export async function searchSessions(query: string, token: string): Promise<SessionInfo[]> {
  const params = new URLSearchParams({ q: query });
  const { sessions } = await (await getAuthed(`/sessions?${params}`, token)).json();
  return sessions;
}

export async function renameSession(id: string, title: string, token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/sessions/${encodeURIComponent(id)}`, {
    method: "PATCH",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ title }),
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to rename conversation");
}

export async function deleteSession(id: string, token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/sessions/${encodeURIComponent(id)}`, {
    method: "DELETE",
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to delete conversation");
}

// Milestone AW — skills for the slash-command popup, alongside the built-ins.
export type SkillInfo = { name: string; description: string };

export async function getSkills(token: string): Promise<SkillInfo[]> {
  const { skills } = await (await getAuthed("/skills", token)).json();
  return skills;
}

export type ActivityItem = {
  id: number;
  kind: string;
  title: string;
  body: string;
  severity: "info" | "success" | "warning" | "error";
  source_key: string;
  read_at: string | null;
  created_at: string;
};

export type RunningTask = {
  id: number;
  goal: string;
  origin: string;
  started_at: string;
};

export type ActivityResponse = {
  items: ActivityItem[];
  running_tasks: RunningTask[];
  unread_count: number;
};

export async function getActivity(token: string): Promise<ActivityResponse> {
  return (await getAuthed("/activity", token)).json();
}

export async function readAllActivity(token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/activity/read-all`, {
    method: "POST", headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to mark activity read");
}

export async function dismissActivity(id: number, token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/activity/${id}`, {
    method: "DELETE", headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to dismiss activity");
}

// Typed deliverables pushed by the backend — since Milestone B they arrive
// over the /device WebSocket (which replaced the /events socket).
export type JarvisEvent =
  | { type: "reminder"; id: number; message: string; fire_at: string }
  | { type: "briefing"; id: number; content: string; created_at: string }
  | { type: "task_result"; id: number; goal: string; content: string; created_at: string }
  | { type: "activity_created"; item: ActivityItem }
  | { type: "task_started"; task: RunningTask }
  | { type: "timer_set"; id: number; label: string; ends_at: string; duration_seconds: number }
  | { type: "timer_done"; id: number; label: string; message: string }
  | { type: "timer_cancelled"; id: number; label: string };

// Everything the /device socket can push (Milestone B device protocol).
export type DeviceMessage =
  | JarvisEvent
  | { type: "state"; value: "listening" | "awake" | "processing" }
  | { type: "display"; role: "user" | "jarvis"; text: string; tools_used?: string[]; images?: string[] }
  | { type: "speak"; audio_b64: string }
  | { type: "speak_done" }
  | { type: "stop_playback" }
  | { type: "approval"; id: string; description: string }
  | { type: "error"; message: string };

export type SetupStatus = {
  needs_onboarding: boolean;
  // model and the two objects below arrived with Milestone BB — a pre-BB
  // backend (e.g. an installed v1.0.1 exe) omits them, and a newer frontend
  // must degrade to its loading fallbacks instead of crashing.
  llm: { provider: string; model?: string; credentials: boolean };
  connection?: {
    origin: "local" | "tunnel" | "telegram";
    remote_restrictions: boolean;
  };
  approvals?: { enabled: boolean };
  ollama: { reachable: boolean; chat_model_pulled: boolean; vision_model_pulled: boolean };
  email: { configured: boolean };
  github: { configured: boolean };
  discord: { configured: boolean };
  telegram: { configured: boolean; paired: boolean };
  homeassistant: { configured: boolean };
  code_sandbox: { enabled: boolean };
  spotify: { credentials: boolean; connected: boolean };
  calendar: { configured: boolean };
  weather: { configured: boolean };
  twofa: { enabled: boolean };
  voice: {
    piper: boolean; kokoro: boolean; wakeword: boolean;
    local?: { state: string; detail: string };
  };
  playwright: { chromium: boolean };
};

export type SetupField = {
  value: string | number | boolean | string[];
  secret: boolean;
  restart_required: boolean;
};

export type SaveResult = { saved: string[]; restart_required: string[] };

export type InstallJob = {
  status: "running" | "done" | "error";
  progress: number | null;
  detail: string;
};

async function getAuthed(path: string, token: string): Promise<Response> {
  const res = await fetch(`${apiBase()}${path}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Request failed");
  return res;
}

export async function getSetupStatus(token: string): Promise<SetupStatus> {
  return (await getAuthed("/setup/status", token)).json();
}

export type RoomLight = {
  id: string;
  name: string;
  state: string;
  available: boolean;
  brightness: number | null;
  color: number[] | null;
  aliases: string[];
};

export type RoomLights = { configured: boolean; lights: RoomLight[] };

export async function getRoomLights(token: string): Promise<RoomLights> {
  return (await getAuthed("/room/lights", token)).json();
}

export type RoomSensor = { id: string; name: string; kind: string; state: string; unit: string; available: boolean };
export type RoomStatus = { configured: boolean; sensors: RoomSensor[] };

export async function getRoomStatus(token: string): Promise<RoomStatus> {
  return (await getAuthed("/room/status", token)).json();
}

export async function controlRoomLight(id: string, action: "on" | "off" | "toggle", token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/room/lights/${encodeURIComponent(id)}/${action}`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new Error(body?.detail || "Could not control that light");
  }
}

export async function setRoomLightBrightness(id: string, brightnessPct: number, token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/room/lights/${encodeURIComponent(id)}`, {
    method: "PUT",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ brightness_pct: brightnessPct }),
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail || "Could not set brightness");
}

// Copy-pasteable troubleshooting dump (version, platform, brain, log tail).
export async function getDiagnostics(token: string): Promise<string> {
  return (await getAuthed("/diagnostics", token)).json().then((d) => d.text as string);
}

export type HealthInfo = {
  status: string;
  version: string;
  build_date: string | null;
  update?: { available: boolean; latest: string | null; url: string | null };
  voice?: { state: string; detail: string };
  // True only for a local caller on a fresh install (default credentials) —
  // lets the login page hint the default login without leaking it off-machine.
  setup_needed?: boolean;
};

// Milestone AQ — /health is unauthenticated (it also carries the stamped build).
export async function getHealth(): Promise<HealthInfo> {
  const res = await fetch(`${apiBase()}/health`);
  if (!res.ok) throw new Error("Request failed");
  return res.json();
}

export async function getSetupConfig(token: string): Promise<Record<string, SetupField>> {
  const { fields } = await (await getAuthed("/setup/config", token)).json();
  return fields;
}

export async function putSetupConfig(
  values: Record<string, unknown>,
  token: string
): Promise<SaveResult> {
  const res = await fetch(`${apiBase()}/setup/config`, {
    method: "PUT",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ values }),
  });
  handleUnauthorized(res);
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail;
    throw new Error(typeof detail === "string" ? detail : "Save failed");
  }
  return res.json();
}

export async function secureCredentials(newPassword: string, token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/setup/secure`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ new_password: newPassword }),
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to update credentials");
}

export async function startInstall(name: string, token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/setup/install/${name}`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok && res.status !== 409) throw new Error("Failed to start install");
}

// Milestone AC — integration test endpoints, Telegram pairing, audio devices.
export type TestResult = { ok: boolean; detail: string };

export async function testIntegration(name: string, token: string): Promise<TestResult> {
  const res = await fetch(`${apiBase()}/setup/test/${name}`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Test failed to start");
  return res.json();
}

export async function pairTelegram(token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/setup/telegram/pair`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail;
    throw new Error(typeof detail === "string" ? detail : "Failed to start pairing");
  }
}

export type AudioDevice = { index: number; name: string; inputs: number; outputs: number };

export async function listAudioDevices(token: string): Promise<AudioDevice[]> {
  const { devices } = await (await getAuthed("/setup/voice/devices", token)).json();
  return devices;
}

export async function getInstallStatus(token: string): Promise<Record<string, InstallJob>> {
  const { jobs } = await (await getAuthed("/setup/install/status", token)).json();
  return jobs;
}

export async function connectSpotify(token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/setup/spotify/connect`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok && res.status !== 409) {
    const detail = (await res.json().catch(() => null))?.detail;
    throw new Error(typeof detail === "string" ? detail : "Failed to start Spotify connect");
  }
}

// Milestone F — voice-satellite device tokens.
export type SatelliteDevice = { id: string; name: string; created_at: string };

export async function listDevices(token: string): Promise<SatelliteDevice[]> {
  return (await getAuthed("/devices", token)).json();
}

export async function createDevice(
  name: string,
  token: string
): Promise<{ id: string; name: string; token: string }> {
  const res = await fetch(`${apiBase()}/devices`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to create device");
  return res.json();
}

export async function revokeDevice(id: string, token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/devices/${id}`, {
    method: "DELETE",
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to revoke device");
}

// Milestone AL — webhook ingress hooks (managed here; token shown once at creation).
export type Webhook = {
  id: number;
  name: string;
  prompt_template: string;
  enabled: boolean;
  created_at: string;
};

export async function listWebhooks(token: string): Promise<Webhook[]> {
  return (await getAuthed("/webhooks", token)).json();
}

export async function createWebhook(
  name: string,
  promptTemplate: string,
  token: string
): Promise<{ id: number; name: string; token: string; url: string }> {
  const res = await fetch(`${apiBase()}/webhooks`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ name, prompt_template: promptTemplate }),
  });
  handleUnauthorized(res);
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail;
    throw new Error(typeof detail === "string" ? detail : "Failed to create webhook");
  }
  return res.json();
}

export async function updateWebhook(id: number, enabled: boolean, token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/webhooks/${id}`, {
    method: "PUT",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to update webhook");
}

export async function deleteWebhook(id: number, token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/webhooks/${id}`, {
    method: "DELETE",
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to delete webhook");
}

// Custom zero-LLM voice/chat phrases (backend/quick_commands.py + phrases_api.py):
// an exact trigger phrase ("daddy's home") mapped to a light/switch action, matched
// with no model round-trip whether typed or spoken through the wake-word voice loop.
export type CustomPhrase = {
  id: number;
  phrase: string;
  action: "on" | "off" | "toggle" | "none";
  device_filter: string;
  spotify_query: string;
  brightness_pct: number | null;
  rgb_color: string;
  created_at: string;
};

export async function listPhrases(token: string): Promise<CustomPhrase[]> {
  return (await getAuthed("/phrases", token)).json();
}

export async function createPhrase(
  phrase: string,
  action: string,
  deviceFilter: string,
  spotifyQuery: string,
  token: string,
  brightnessPct?: number | null,
  rgbColor = ""
): Promise<{ id: number }> {
  const res = await fetch(`${apiBase()}/phrases`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ phrase, action, device_filter: deviceFilter, spotify_query: spotifyQuery, brightness_pct: brightnessPct, rgb_color: rgbColor }),
  });
  handleUnauthorized(res);
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail;
    throw new Error(typeof detail === "string" ? detail : "Failed to create phrase");
  }
  return res.json();
}

export async function deletePhrase(id: number, token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/phrases/${id}`, {
    method: "DELETE",
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to delete phrase");
}

// Milestone Z — recurring scheduled tasks (created via chat; managed here).
export type ScheduledTask = {
  id: number;
  prompt: string;
  schedule: string;
  next_run_at: string;
  enabled: boolean;
  created_at: string;
};

export async function listSchedules(token: string): Promise<ScheduledTask[]> {
  return (await getAuthed("/schedules", token)).json();
}

export async function updateSchedule(id: number, enabled: boolean, token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/schedules/${id}`, {
    method: "PUT",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to update schedule");
}

export async function deleteSchedule(id: number, token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/schedules/${id}`, {
    method: "DELETE",
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to delete schedule");
}

// Milestone AZ — Scheduled (upcoming) panel: reminders + recurring tasks +
// active timers. Recurring tasks reuse the /schedules routes above; reminders
// cancel here; timers are read-only.
export type UpcomingReminder = { id: number; message: string; fire_at: string; condition: string };
export type UpcomingTimer = { id: number; label: string; ends_at: string };

export type ScheduledResponse = {
  reminders: UpcomingReminder[];
  schedules: ScheduledTask[];
  timers: UpcomingTimer[];
};

export async function getScheduled(token: string): Promise<ScheduledResponse> {
  return (await getAuthed("/scheduled", token)).json();
}

export async function cancelReminder(id: number, token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/reminders/${id}`, {
    method: "DELETE", headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to cancel reminder");
}

// Milestone AV — memory viewer/editor (Settings Memory tab). Creation stays
// chat-driven; these manage what exists.
export type MemoryNoteRef = { id: number; title: string };
export type MemoryContactRef = { id: number; name: string; relationship: string };
export type MemoryContact = {
  name: string;
  email: string;
  phone: string;
  relationship: string;
  notes: string;
};
export type MemoryOverview = {
  facts: Record<string, string>;
  summary: string;
  notes: MemoryNoteRef[];
  contacts: MemoryContactRef[];
};

export async function getMemoryOverview(token: string): Promise<MemoryOverview> {
  return (await getAuthed("/memory", token)).json();
}

async function memoryMutate(path: string, method: "PUT" | "DELETE", token: string, body?: object): Promise<void> {
  const res = await fetch(`${apiBase()}${path}`, {
    method,
    headers: body
      ? { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }
      : { Authorization: `Bearer ${token}` },
    body: body ? JSON.stringify(body) : undefined,
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Request failed");
}

export async function putFact(key: string, value: string, token: string): Promise<void> {
  return memoryMutate("/memory/facts", "PUT", token, { key, value });
}

export async function deleteFact(key: string, token: string): Promise<void> {
  return memoryMutate(`/memory/facts?key=${encodeURIComponent(key)}`, "DELETE", token);
}

export async function putSummary(content: string, token: string): Promise<void> {
  return memoryMutate("/memory/summary", "PUT", token, { content });
}

export async function getNote(title: string, token: string): Promise<{ title: string; body: string }> {
  return (await getAuthed(`/memory/note?title=${encodeURIComponent(title)}`, token)).json();
}

export async function putNote(title: string, body: string, token: string): Promise<void> {
  return memoryMutate("/memory/notes", "PUT", token, { title, body });
}

export async function deleteNote(title: string, token: string): Promise<void> {
  return memoryMutate(`/memory/notes?title=${encodeURIComponent(title)}`, "DELETE", token);
}

export async function getContact(name: string, token: string): Promise<MemoryContact> {
  return (await getAuthed(`/memory/contact?name=${encodeURIComponent(name)}`, token)).json();
}

export async function putContact(contact: MemoryContact, token: string): Promise<void> {
  return memoryMutate("/memory/contacts", "PUT", token, contact);
}

export async function deleteContact(name: string, token: string): Promise<void> {
  return memoryMutate(`/memory/contacts?name=${encodeURIComponent(name)}`, "DELETE", token);
}

// Milestone J — security log (tool-call audit).
export type AuditEntry = {
  id: number;
  created_at: string;
  tool: string;
  origin: string;
  status: string;
  detail: string;
  session_id: string;
};

export async function getAuditLog(token: string, limit = 50): Promise<AuditEntry[]> {
  const { entries } = await (await getAuthed(`/audit?limit=${limit}`, token)).json();
  return entries;
}

// Milestone AO — LLM metrics (read-only panel beside the Security log).
export type LlmMetricRow = {
  id: number;
  created_at: string;
  context: string;
  model: string;
  latency_ms: number;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  retried: number;
};

export type LlmContextStat = {
  calls: number;
  retries: number;
  avg_latency_ms: number;
  p95_latency_ms: number;
};

export type LlmMetrics = {
  recent: LlmMetricRow[];
  window_hours: number;
  contexts: Record<string, LlmContextStat>;
  tokens: { prompt: number; completion: number; total: number };
};

export async function getLlmMetrics(token: string, limit = 50): Promise<LlmMetrics> {
  return (await getAuthed(`/metrics/llm?limit=${limit}`, token)).json();
}

export type PerformanceStage = { calls: number; last_ms: number; avg_ms: number; p95_ms: number };
export type PerformanceMetrics = { stages: Record<string, PerformanceStage> };

export async function getPerformanceMetrics(token: string): Promise<PerformanceMetrics> {
  return (await getAuthed("/metrics/performance", token)).json();
}

export async function exportPersonalSetup(token: string): Promise<Blob> {
  const res = await fetch(`${apiBase()}/transfer/export`, { headers: { Authorization: `Bearer ${token}` } });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to export setup");
  return res.blob();
}

export async function importPersonalSetup(data: unknown, token: string): Promise<{ settings_imported: number; phrases_imported: number }> {
  const res = await fetch(`${apiBase()}/transfer/import`, { method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }, body: JSON.stringify(data) });
  handleUnauthorized(res);
  if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? "Failed to import setup");
  return res.json();
}

export type SceneAction = { kind: "lights" | "spotify" | "launch"; target: string; action: "on" | "off" | "toggle" | "play"; brightness_pct?: number | null; rgb_color?: string };
export type RoomScene = { id: number; name: string; trigger: string; actions: SceneAction[]; created_at: string; updated_at: string };
export async function listScenes(token: string): Promise<RoomScene[]> { return (await getAuthed("/scenes", token)).json(); }
export async function createScene(name: string, trigger: string, actions: SceneAction[], token: string): Promise<{ id: number }> {
  const res = await fetch(`${apiBase()}/scenes`, { method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }, body: JSON.stringify({ name, trigger, actions }) });
  handleUnauthorized(res); if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? "Failed to save scene"); return res.json();
}
export async function runScene(id: number, token: string): Promise<{ name: string; results: string[] }> { const res = await fetch(`${apiBase()}/scenes/${id}/run`, { method: "POST", headers: { Authorization: `Bearer ${token}` } }); handleUnauthorized(res); if (!res.ok) throw new Error("Failed to run scene"); return res.json(); }
export async function deleteScene(id: number, token: string): Promise<void> { const res = await fetch(`${apiBase()}/scenes/${id}`, { method: "DELETE", headers: { Authorization: `Bearer ${token}` } }); handleUnauthorized(res); if (!res.ok) throw new Error("Failed to delete scene"); }

export type DeskSnapshot = { weather: string; calendar: string; now_playing: string; presence: RoomSensor | null };
export async function getDeskSnapshot(token: string): Promise<DeskSnapshot> { return (await getAuthed("/desk/snapshot", token)).json(); }
export type MediaTrack = { name: string; artists: string; album: string; artwork: string; duration_ms: number; progress_ms: number };
export type MediaQueueItem = { name: string; artists: string; artwork: string };
export type MediaPlaylist = { name: string; uri: string; artwork: string; tracks: number };
export type MediaStatus = { spotify: { configured: boolean; playing?: boolean; volume?: number | null; track?: MediaTrack | null; error?: string }; queue: MediaQueueItem[]; playlists: MediaPlaylist[]; apps: string[] };
export async function getMediaStatus(token: string): Promise<MediaStatus> { return (await getAuthed("/media/status", token)).json(); }
export async function controlMedia(action: "pause" | "next" | "resume", token: string): Promise<{ result: string }> { const res = await fetch(`${apiBase()}/media/${action}`, { method: "POST", headers: { Authorization: `Bearer ${token}` } }); handleUnauthorized(res); if (!res.ok) throw new Error("Media control failed"); return res.json(); }
export async function setMediaVolume(level: number, token: string): Promise<void> { const res = await fetch(`${apiBase()}/media/volume/${level}`, { method: "POST", headers: { Authorization: `Bearer ${token}` } }); handleUnauthorized(res); if (!res.ok) throw new Error("Volume change failed"); }
export async function playMediaPlaylist(uri: string, token: string): Promise<{ result: string }> {
  const res = await fetch(`${apiBase()}/media/playlist?uri=${encodeURIComponent(uri)}`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Playlist start failed");
  return res.json();
}
export type OrganizerFile = { name: string; category: string; size: number; version: string };
export type OrganizerResult = { moved: string[]; failed: { name: string; reason: string }[] };
export async function getOrganizerPlan(token: string): Promise<{ files: OrganizerFile[] }> { return (await getAuthed("/organizer/plan", token)).json(); }
export async function applyOrganizer(files: OrganizerFile[], token: string): Promise<OrganizerResult> {
  const names = files.map(({ name }) => name);
  const versions = Object.fromEntries(files.map(({ name, version }) => [name, version]));
  const res = await fetch(`${apiBase()}/organizer/apply`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ names, versions }),
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("File organization failed");
  return res.json();
}
export type SkillCatalog = { installed: SkillInfo[]; starters: (SkillInfo & { installed: boolean })[] };
export async function getSkillCatalog(token: string): Promise<SkillCatalog> { return (await getAuthed("/skills/catalog", token)).json(); }
export async function installStarterSkill(name: string, token: string): Promise<void> { const res = await fetch(`${apiBase()}/skills/catalog/${encodeURIComponent(name)}`, { method: "POST", headers: { Authorization: `Bearer ${token}` } }); handleUnauthorized(res); if (!res.ok) throw new Error("Skill install failed"); }
export type Routine = { id: number; name: string; scene_trigger: string; schedule: string; condition: string; enabled: boolean };
export async function listRoutines(token: string): Promise<Routine[]> { return (await getAuthed("/routines", token)).json(); }
export async function updateRoutine(routine: Routine, token: string): Promise<void> { const res = await fetch(`${apiBase()}/routines/${routine.id}`, { method: "PUT", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }, body: JSON.stringify(routine) }); handleUnauthorized(res); if (!res.ok) throw new Error("Failed to save routine"); }
export async function runRoutine(id: number, token: string): Promise<{ results: string[] }> { const res = await fetch(`${apiBase()}/routines/${id}/run`, { method: "POST", headers: { Authorization: `Bearer ${token}` } }); handleUnauthorized(res); if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? "Failed to run routine"); return res.json(); }
export type MemoryFact = { key: string; value: string; pinned: boolean; updated_at: string };
export type MemoryDashboard = { facts: MemoryFact[]; preferences: MemoryFact[]; recent_decisions: { content: string; created_at: string }[] };
export async function getMemoryDashboard(token: string): Promise<MemoryDashboard> { return (await getAuthed("/memory/dashboard", token)).json(); }
export async function pinMemoryFact(key: string, pinned: boolean, token: string): Promise<void> { const res = await fetch(`${apiBase()}/memory/facts/pin?key=${encodeURIComponent(key)}`, { method: "PUT", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }, body: JSON.stringify({ pinned }) }); handleUnauthorized(res); if (!res.ok) throw new Error("Failed to pin memory"); }

// Milestone J — 2FA (TOTP) enrollment.
export type TwoFAGenerate = { secret: string; uri: string; qr: string };

export async function generate2FA(token: string): Promise<TwoFAGenerate> {
  const res = await fetch(`${apiBase()}/setup/2fa/generate`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to generate a 2FA secret");
  return res.json();
}

export async function enable2FA(secret: string, code: string, token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/setup/2fa/enable`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ secret, code }),
  });
  handleUnauthorized(res);
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail;
    throw new Error(typeof detail === "string" ? detail : "Failed to enable 2FA");
  }
}

export async function disable2FA(code: string, token: string): Promise<void> {
  const res = await fetch(`${apiBase()}/setup/2fa/disable`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ code }),
  });
  handleUnauthorized(res);
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail;
    throw new Error(typeof detail === "string" ? detail : "Failed to disable 2FA");
  }
}

// Milestone BH — workspace panels (terminal, browser view, session diffs).
export type WorkspaceEdit = { path: string; ts: number; created: boolean; diff: string };

export type BrowserState =
  | { active: true; url: string; title: string; screenshot: string }
  | { active: false; error?: string };

export async function getWorkspaceDiffs(token: string): Promise<WorkspaceEdit[]> {
  return (await (await getAuthed("/workspace/diffs", token)).json()).edits;
}

export async function getBrowserState(token: string): Promise<BrowserState> {
  return (await getAuthed("/workspace/browser", token)).json();
}

// Milestone BN — user-driven actions against the agent's browser session.
export type BrowserAction =
  | { kind: "navigate"; url: string }
  | { kind: "click"; x: number; y: number }
  | { kind: "type"; text: string }
  | { kind: "press"; key: string }
  | { kind: "scroll"; dy: number }
  | { kind: "back" }
  | { kind: "reload" };

export async function sendBrowserAction(
  action: BrowserAction,
  token: string
): Promise<{ result: string; state: BrowserState }> {
  const res = await fetch(`${apiBase()}/workspace/browser/action`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify(action),
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? "Browser action failed");
  return res.json();
}

export async function runWorkspaceCommand(
  command: string,
  token: string
): Promise<{ output: string; cwd: string }> {
  const res = await fetch(`${apiBase()}/workspace/shell`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ command }),
  });
  handleUnauthorized(res);
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail;
    throw new Error(typeof detail === "string" ? detail : "Command failed");
  }
  return res.json();
}
