const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export async function login(username: string, password: string): Promise<string> {
  const form = new FormData();
  form.append("username", username);
  form.append("password", password);
  const res = await fetch(`${API}/auth/login`, { method: "POST", body: form });
  if (!res.ok) throw new Error("Login failed");
  const { access_token } = await res.json();
  return access_token;
}

export type ChatResponse = {
  response: string;
  session_id: string;
  approval_id?: string | null;
  approval_description?: string | null;
};

function handleUnauthorized(res: Response) {
  if (res.status === 401) {
    localStorage.removeItem("token");
    window.location.href = "/login";
    throw new Error("Unauthorized");
  }
}

async function postJson(path: string, body: object, token: string): Promise<ChatResponse> {
  const res = await fetch(`${API}${path}`, {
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

export async function transcribeAudio(blob: Blob, token: string): Promise<string> {
  const form = new FormData();
  form.append("file", blob, "recording.webm");
  const res = await fetch(`${API}/voice/transcribe`, {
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
  const res = await fetch(`${API}/voice/speak`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  handleUnauthorized(res);
  if (!res.ok) throw new Error("Speech synthesis failed");
  return res.blob();
}
