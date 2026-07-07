export function apiBase(): string {
  if (process.env.NEXT_PUBLIC_API_URL) return process.env.NEXT_PUBLIC_API_URL;
  if (typeof window !== "undefined") return `${window.location.protocol}//${window.location.hostname}:8000`;
  return "http://localhost:8000";
}

export async function login(username: string, password: string): Promise<string> {
  const form = new FormData();
  form.append("username", username);
  form.append("password", password);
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

export type StreamEvent =
  | { type: "token"; text: string }
  | { type: "tool"; name: string }
  | { type: "approval"; id: string; description: string }
  | { type: "done"; session_id: string; tools_used: string[] }
  | { type: "error"; message: string; session_id: string };

export async function* streamMessage(
  message: string,
  sessionId: string | null,
  token: string
): AsyncGenerator<StreamEvent> {
  const res = await fetch(`${apiBase()}/chat/stream`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ message, session_id: sessionId }),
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

export type DueReminder = { id: number; message: string; fire_at: string };

export async function getDueReminders(token: string): Promise<DueReminder[]> {
  const res = await fetch(`${apiBase()}/reminders/due`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to fetch reminders");
  return res.json();
}

export type DueBriefing = { id: number; content: string; created_at: string };

export async function getDueBriefings(token: string): Promise<DueBriefing[]> {
  const res = await fetch(`${apiBase()}/briefings/due`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Failed to fetch briefings");
  return res.json();
}
