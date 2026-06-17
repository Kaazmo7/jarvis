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

export async function sendMessage(
  message: string,
  sessionId: string | null,
  token: string
): Promise<{ response: string; session_id: string }> {
  const res = await fetch(`${API}/chat`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ message, session_id: sessionId }),
  });
  if (res.status === 401) {
    localStorage.removeItem("token");
    window.location.href = "/login";
    throw new Error("Unauthorized");
  }
  if (!res.ok) throw new Error("Request failed");
  return res.json();
}
