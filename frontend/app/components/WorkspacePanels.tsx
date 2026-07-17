"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  getBrowserState,
  getWorkspaceDiffs,
  runWorkspaceCommand,
  type BrowserState,
  type WorkspaceEdit,
} from "@/lib/api";
import Overlay from "@/app/components/Overlay";

// Milestone BH — the workspace toolbar: terminal, browser view, session
// diffs, and the overflow menu, as top-right drawers over the chat. The
// component stays mounted while the shell lives, so terminal scrollback and
// dot state survive open/close. Dots are set by the page when matching tool
// events stream in (run_shell → terminal, browser_* → browser, write_file →
// diff) and cleared here on open.

export type WorkspaceDots = { terminal: boolean; browser: boolean; diff: boolean };

type Props = {
  token: string;
  // Origin is tunnel/unknown — the terminal button doesn't render at all
  // (the backend 403s tunnel requests regardless; this mirrors _REMOTE_BLOCKED).
  remote: boolean;
  dots: WorkspaceDots;
  onClearDot: (key: keyof WorkspaceDots) => void;
  onHelp: () => void;
  onActivity: () => void;
  onScheduled: () => void;
  onSignOut: () => void;
};

type Panel = "terminal" | "browser" | "diff" | "menu" | null;

type TermEntry = { command: string; output: string };

export default function WorkspacePanels({
  token, remote, dots, onClearDot, onHelp, onActivity, onScheduled, onSignOut,
}: Props) {
  const router = useRouter();
  const [panel, setPanel] = useState<Panel>(null);

  const openPanel = (next: Exclude<Panel, null | "menu">) => {
    onClearDot(next);
    setPanel(next);
  };

  return (
    <>
      <div className="pointer-events-auto flex items-center gap-1">
        {!remote && (
          <ToolButton label="Terminal" dot={dots.terminal} onClick={() => openPanel("terminal")}>
            <TerminalIcon />
          </ToolButton>
        )}
        <ToolButton label="Browser view" dot={dots.browser} onClick={() => openPanel("browser")}>
          <GlobeIcon />
        </ToolButton>
        <ToolButton label="File changes" dot={dots.diff} onClick={() => openPanel("diff")}>
          <DiffIcon />
        </ToolButton>
        <ToolButton label="More" onClick={() => setPanel("menu")}>
          <KebabIcon />
        </ToolButton>
      </div>

      <TerminalDrawer open={panel === "terminal"} token={token} onClose={() => setPanel(null)} />
      <BrowserDrawer open={panel === "browser"} token={token} onClose={() => setPanel(null)} />
      <DiffDrawer open={panel === "diff"} token={token} onClose={() => setPanel(null)} />

      {/* Overflow menu — Overlay for free Esc/focus handling; transparent
          backdrop so it reads as a menu, not a modal. */}
      <Overlay
        open={panel === "menu"}
        onClose={() => setPanel(null)}
        label="More actions"
        backdropLabel="Close menu"
        backdropClassName="bg-transparent"
        panelClassName="absolute right-4 top-14 w-52 overflow-hidden rounded-lg border border-line bg-sidebar shadow-2xl"
      >
        {(
          [
            ["Capabilities", onHelp],
            ["Activity", onActivity],
            ["Scheduled", onScheduled],
            ["Settings", () => router.push("/settings")],
            ["Sign out", onSignOut],
          ] as const
        ).map(([label, action]) => (
          <button
            key={label}
            type="button"
            onClick={() => { setPanel(null); action(); }}
            className={`block min-h-11 w-full px-4 text-left text-sm transition-colors hover:bg-zinc-800 ${
              label === "Sign out" ? "border-t border-line text-zinc-500 hover:text-red-300" : "text-zinc-300 hover:text-white"
            }`}
          >
            {label}
          </button>
        ))}
      </Overlay>
    </>
  );
}

function ToolButton({ label, dot, onClick, children }: {
  label: string; dot?: boolean; onClick: () => void; children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className="relative flex h-9 w-9 items-center justify-center rounded-lg border border-line bg-zinc-900/80 text-zinc-500 transition-colors hover:border-cyan-800/60 hover:text-cyan-300"
    >
      {children}
      {dot && <span className="absolute right-1 top-1 h-1.5 w-1.5 rounded-full bg-cyan-400" aria-hidden="true" />}
    </button>
  );
}

// --- Terminal ---------------------------------------------------------------

function TerminalDrawer({ open, token, onClose }: { open: boolean; token: string; onClose: () => void }) {
  const [entries, setEntries] = useState<TermEntry[]>([]);
  const [cwd, setCwd] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight });
  }, [entries]);

  // Keep the command input focused: on open (this effect runs after Overlay's
  // generic initial-focus, which would otherwise land on the ✕ button — Enter
  // would close the drawer) and again when a run finishes re-enabling it.
  useEffect(() => {
    if (open && !busy) inputRef.current?.focus();
  }, [open, busy]);

  const run = async () => {
    const command = input.trim();
    if (!command || busy) return;
    setInput("");
    setBusy(true);
    try {
      const res = await runWorkspaceCommand(command, token);
      setCwd(res.cwd);
      setEntries((prev) => [...prev, { command, output: res.output }]);
    } catch (e) {
      setEntries((prev) => [...prev, { command, output: e instanceof Error ? e.message : "Command failed" }]);
    } finally {
      setBusy(false);
    }
  };

  if (!open) return null;
  return (
    <Overlay
      open={open}
      onClose={onClose}
      labelledBy="terminal-title"
      backdropLabel="Close terminal"
      panelClassName="absolute inset-y-0 right-0 flex w-full flex-col border-l border-line bg-sidebar shadow-2xl sm:w-[520px]"
    >
      <header className="flex items-center justify-between border-b border-line px-5 py-4">
        <div>
          <h2 id="terminal-title" className="text-base font-medium text-zinc-100">Terminal</h2>
          <p className="mt-0.5 truncate font-hudmono text-xs text-zinc-500">{cwd ?? "Commands run on the Jarvis host"}</p>
        </div>
        <button onClick={onClose} aria-label="Close terminal" className="min-h-11 min-w-11 rounded-lg text-zinc-400 hover:bg-zinc-800 hover:text-white">✕</button>
      </header>
      <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto bg-black/40 p-4 font-hudmono text-[12px] leading-relaxed">
        {entries.length === 0 && (
          <p className="text-zinc-600">Runs through the same executor and audit log as Jarvis&apos;s own shell tool. Local connections only.</p>
        )}
        {entries.map((entry, i) => (
          <div key={i} className={i > 0 ? "mt-3" : ""}>
            <div className="flex gap-2 text-cyan-400"><span aria-hidden="true">$</span><span className="min-w-0 break-words text-zinc-200">{entry.command}</span></div>
            <pre className="mt-1 whitespace-pre-wrap break-words text-zinc-400">{entry.output}</pre>
          </div>
        ))}
        {busy && <p className="mt-3 text-zinc-600">Running…</p>}
      </div>
      <form
        onSubmit={(e) => { e.preventDefault(); void run(); }}
        className="flex items-center gap-2 border-t border-line px-4 py-3"
      >
        <span aria-hidden="true" className="font-hudmono text-sm text-cyan-500">$</span>
        <input
          ref={inputRef}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={busy}
          aria-label="Command"
          placeholder="command"
          autoComplete="off"
          spellCheck={false}
          className="field-calm min-h-11 w-full min-w-0 flex-1 bg-transparent font-hudmono text-sm text-zinc-100 outline-none placeholder:text-zinc-700"
        />
        <button
          type="submit"
          disabled={busy || !input.trim()}
          className="min-h-11 rounded-lg border border-line bg-zinc-900 px-3 text-xs text-zinc-300 transition-colors hover:bg-zinc-800 disabled:opacity-40"
        >
          Run
        </button>
      </form>
    </Overlay>
  );
}

// --- Browser view -----------------------------------------------------------

function BrowserDrawer({ open, token, onClose }: { open: boolean; token: string; onClose: () => void }) {
  const [state, setState] = useState<BrowserState | null>(null);

  const refresh = useCallback(async () => {
    try {
      setState(await getBrowserState(token));
    } catch {
      setState({ active: false, error: "Could not reach the backend." });
    }
  }, [token]);

  // Fetch on open, then poll while open — the agent may be mid-browse.
  useEffect(() => {
    if (!open) return;
    void refresh();
    const timer = window.setInterval(() => void refresh(), 4000);
    return () => clearInterval(timer);
  }, [open, refresh]);

  if (!open) return null;
  return (
    <Overlay
      open={open}
      onClose={onClose}
      labelledBy="browser-title"
      backdropLabel="Close browser view"
      panelClassName="absolute inset-y-0 right-0 flex w-full flex-col border-l border-line bg-sidebar shadow-2xl sm:w-[560px]"
    >
      <header className="flex items-center justify-between gap-3 border-b border-line px-5 py-4">
        <div className="min-w-0">
          <h2 id="browser-title" className="text-base font-medium text-zinc-100">Browser</h2>
          <p className="mt-0.5 truncate font-hudmono text-xs text-zinc-500">
            {state?.active ? state.url : "What Jarvis's browser automation sees — read-only"}
          </p>
        </div>
        <button onClick={onClose} aria-label="Close browser view" className="min-h-11 min-w-11 shrink-0 rounded-lg text-zinc-400 hover:bg-zinc-800 hover:text-white">✕</button>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        {state?.active ? (
          <>
            <p className="truncate text-sm text-zinc-200">{state.title || "(untitled page)"}</p>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={`data:image/png;base64,${state.screenshot}`}
              alt={`Screenshot of ${state.title || state.url}`}
              className="mt-3 w-full rounded-lg border border-line"
            />
          </>
        ) : (
          <p className="surface-card p-5 text-center text-sm text-zinc-500">
            {state === null ? "Loading…" : "No active browser session. It appears here when Jarvis uses a browser tool."}
          </p>
        )}
      </div>
    </Overlay>
  );
}

// --- Diffs ------------------------------------------------------------------

function diffLineClass(line: string): string {
  if (line.startsWith("+")) return "text-emerald-400";
  if (line.startsWith("-")) return "text-red-400";
  if (line.startsWith("@@")) return "text-cyan-500";
  return "text-zinc-500";
}

function DiffDrawer({ open, token, onClose }: { open: boolean; token: string; onClose: () => void }) {
  const [edits, setEdits] = useState<WorkspaceEdit[] | null>(null);

  useEffect(() => {
    if (!open) return;
    getWorkspaceDiffs(token).then(setEdits).catch(() => setEdits([]));
  }, [open, token]);

  if (!open) return null;
  return (
    <Overlay
      open={open}
      onClose={onClose}
      labelledBy="diff-title"
      backdropLabel="Close file changes"
      panelClassName="absolute inset-y-0 right-0 flex w-full flex-col border-l border-line bg-sidebar shadow-2xl sm:w-[560px]"
    >
      <header className="flex items-center justify-between border-b border-line px-5 py-4">
        <div>
          <h2 id="diff-title" className="text-base font-medium text-zinc-100">File changes</h2>
          <p className="mt-0.5 text-xs text-zinc-500">Files Jarvis wrote this session, newest first</p>
        </div>
        <button onClick={onClose} aria-label="Close file changes" className="min-h-11 min-w-11 rounded-lg text-zinc-400 hover:bg-zinc-800 hover:text-white">✕</button>
      </header>
      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-4">
        {edits === null ? (
          <p className="surface-card p-5 text-center text-sm text-zinc-500">Loading…</p>
        ) : edits.length === 0 ? (
          <p className="surface-card p-5 text-center text-sm text-zinc-500">No file changes yet this session.</p>
        ) : (
          edits.map((edit, i) => (
            <details key={i} className="group surface-card">
              <summary className="flex min-h-12 cursor-pointer list-none items-center gap-3 px-3 py-2">
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-hudmono text-sm text-zinc-200">{edit.path}</span>
                  <span className="font-hudmono text-[10px] text-zinc-600">
                    {new Date(edit.ts * 1000).toLocaleTimeString()}
                    {edit.created && <span className="ml-2 text-emerald-500">new file</span>}
                  </span>
                </span>
                <span className="text-zinc-600 group-open:rotate-90">›</span>
              </summary>
              <pre className="max-h-80 overflow-auto border-t border-line bg-black/40 px-3 py-2 font-hudmono text-[11px] leading-relaxed">
                {edit.diff.split("\n").map((line, j) => (
                  <span key={j} className={`block whitespace-pre-wrap break-words ${diffLineClass(line)}`}>{line || " "}</span>
                ))}
              </pre>
            </details>
          ))
        )}
      </div>
    </Overlay>
  );
}

// --- Icons ------------------------------------------------------------------

function TerminalIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="h-4 w-4" aria-hidden="true">
      <path d="M4 17l6-5-6-5M12 19h8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function GlobeIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="h-4 w-4" aria-hidden="true">
      <circle cx="12" cy="12" r="9" />
      <path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18" strokeLinecap="round" />
    </svg>
  );
}

function DiffIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="h-4 w-4" aria-hidden="true">
      <path d="M7 3v10M3 7h8M7 17v4M15 3v4M15 13v8M11 17h8" strokeLinecap="round" />
    </svg>
  );
}

function KebabIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className="h-4 w-4" aria-hidden="true">
      <circle cx="12" cy="5" r="1.6" /><circle cx="12" cy="12" r="1.6" /><circle cx="12" cy="19" r="1.6" />
    </svg>
  );
}
