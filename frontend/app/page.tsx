"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { approveAction, ChatResponse, sendMessage } from "@/lib/api";

type Message = { role: "user" | "jarvis"; text: string };
type PendingApproval = { id: string; description: string };

export default function ChatPage() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [token, setToken] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [pendingApproval, setPendingApproval] = useState<PendingApproval | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const router = useRouter();

  useEffect(() => {
    const t = localStorage.getItem("token");
    if (!t) { router.replace("/login"); return; }
    setToken(t);
  }, [router]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  function handleChatResponse(res: ChatResponse) {
    setSessionId(res.session_id);
    if (res.approval_id) {
      setPendingApproval({ id: res.approval_id, description: res.approval_description ?? "" });
    } else {
      setMessages((prev) => [...prev, { role: "jarvis", text: res.response }]);
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if (!text || !token || loading || pendingApproval) return;

    setInput("");
    setMessages((prev) => [...prev, { role: "user", text }]);
    setLoading(true);

    try {
      handleChatResponse(await sendMessage(text, sessionId, token));
    } catch {
      setMessages((prev) => [
        ...prev,
        { role: "jarvis", text: "Error — is the backend running?" },
      ]);
    } finally {
      setLoading(false);
      inputRef.current?.focus();
    }
  }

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
        { role: "jarvis", text: "Error — is the backend running?" },
      ]);
    } finally {
      setLoading(false);
      inputRef.current?.focus();
    }
  }

  if (!token) return null;

  return (
    <div className="flex flex-col h-full bg-gray-950 text-gray-100">
      {/* Header */}
      <header className="flex items-center justify-between px-4 py-3 border-b border-gray-800 shrink-0">
        <span className="font-mono text-sm tracking-widest text-blue-400">JARVIS</span>
        <button
          onClick={() => { localStorage.removeItem("token"); router.replace("/login"); }}
          className="text-xs text-gray-500 hover:text-gray-300 transition-colors"
        >
          sign out
        </button>
      </header>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto px-4 py-4 space-y-3">
        {messages.length === 0 && (
          <p className="text-center text-gray-600 text-sm mt-20">How can I help?</p>
        )}
        {messages.map((msg, i) => (
          <div key={i} className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}>
            <div
              className={`max-w-[75%] rounded-2xl px-4 py-2.5 text-sm whitespace-pre-wrap leading-relaxed ${
                msg.role === "user"
                  ? "bg-blue-600 text-white rounded-br-sm"
                  : "bg-gray-800 text-gray-100 rounded-bl-sm"
              }`}
            >
              {msg.text}
            </div>
          </div>
        ))}
        {loading && (
          <div className="flex justify-start">
            <div className="bg-gray-800 rounded-2xl rounded-bl-sm px-4 py-2.5">
              <span className="text-gray-400 text-sm animate-pulse">···</span>
            </div>
          </div>
        )}
        {pendingApproval && (
          <div className="flex justify-start">
            <div className="max-w-[75%] rounded-2xl rounded-bl-sm bg-amber-950 border border-amber-700 px-4 py-3 text-sm">
              <p className="text-amber-200 whitespace-pre-wrap leading-relaxed mb-3">
                {pendingApproval.description}
              </p>
              <div className="flex gap-2">
                <button
                  onClick={() => handleApproval(true)}
                  disabled={loading}
                  className="bg-amber-600 hover:bg-amber-500 disabled:opacity-40 rounded-lg px-3 py-1.5 text-xs font-medium text-white transition-colors cursor-pointer"
                >
                  Approve
                </button>
                <button
                  onClick={() => handleApproval(false)}
                  disabled={loading}
                  className="bg-gray-700 hover:bg-gray-600 disabled:opacity-40 rounded-lg px-3 py-1.5 text-xs font-medium text-gray-200 transition-colors cursor-pointer"
                >
                  Deny
                </button>
              </div>
            </div>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      {/* Input */}
      <form
        onSubmit={handleSubmit}
        className="flex gap-2 px-4 py-3 border-t border-gray-800 shrink-0"
      >
        <input
          ref={inputRef}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Message Jarvis..."
          disabled={loading || !!pendingApproval}
          className="flex-1 bg-gray-800 rounded-xl px-4 py-2.5 text-sm text-gray-100 outline-none focus:ring-1 focus:ring-blue-500 placeholder-gray-500 disabled:opacity-50"
        />
        <button
          type="submit"
          disabled={loading || !!pendingApproval || !input.trim()}
          className="bg-blue-600 hover:bg-blue-500 disabled:opacity-40 rounded-xl px-4 py-2.5 text-sm font-medium text-white transition-colors cursor-pointer"
        >
          Send
        </button>
      </form>
    </div>
  );
}
