"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import "@xterm/xterm/css/xterm.css";
import {
  apiBase,
  getBrowserState,
  getWorkspaceDiffs,
  runWorkspaceCommand,
  type BrowserState,
  type WorkspaceEdit,
} from "@/lib/api";
import Overlay from "@/app/components/Overlay";
import { clampSize, loadSize, saveSize, type DockPosition } from "@/lib/layoutPrefs";

// Milestone BH/BJ/BK — the workspace toolbar: terminal, browser view, session
// diffs, and the overflow menu, rendered inside the page's top bar.
// Terminal and browser live in a shared
// full-height dock beside the chat column (VS Code style — the chat shrinks
// rather than being covered, so chat and panel stay interactive at once),
// switchable via tabs; diff stays a top-right drawer. Dots are set by the
// page when matching tool events stream in (run_shell → terminal,
// browser_* → browser, write_file → diff) and cleared on open.

export type WorkspaceDots = { terminal: boolean; browser: boolean; diff: boolean };
export type DockTab = "terminal" | "browser";

type Props = {
  token: string;
  // Origin is tunnel/unknown — the terminal button doesn't render at all
  // (the backend 403s tunnel requests regardless; this mirrors _REMOTE_BLOCKED).
  remote: boolean;
  dots: WorkspaceDots;
  dockTab: DockTab | null;
  onDockToggle: (tab: DockTab) => void;
  onClearDot: (key: keyof WorkspaceDots) => void;
  onHelp: () => void;
  onActivity: () => void;
  onScheduled: () => void;
  onSignOut: () => void;
};

type Panel = "diff" | "menu" | null;

type TermEntry = { command: string; output: string };

export default function WorkspacePanels({
  token, remote, dots, dockTab, onDockToggle, onClearDot,
  onHelp, onActivity, onScheduled, onSignOut,
}: Props) {
  const router = useRouter();
  const [panel, setPanel] = useState<Panel>(null);
  // Anchor the overflow menu under its button — a fixed right-edge offset
  // would miss when the dock pushes the toolbar left.
  const [menuPos, setMenuPos] = useState({ top: 56, right: 16 });

  return (
    <>
      <div className="flex shrink-0 items-center gap-1">
        {!remote && (
          <ToolButton
            label={dockTab === "terminal" ? "Close terminal" : "Open terminal"}
            dot={dots.terminal}
            active={dockTab === "terminal"}
            onClick={() => onDockToggle("terminal")}
          >
            <TerminalIcon />
          </ToolButton>
        )}
        <ToolButton
          label={dockTab === "browser" ? "Close browser view" : "Browser view"}
          dot={dots.browser}
          active={dockTab === "browser"}
          onClick={() => onDockToggle("browser")}
        >
          <GlobeIcon />
        </ToolButton>
        <ToolButton label="File changes" dot={dots.diff} onClick={() => { onClearDot("diff"); setPanel("diff"); }}>
          <DiffIcon />
        </ToolButton>
        <ToolButton
          label="More"
          onClick={(event) => {
            const rect = event.currentTarget.getBoundingClientRect();
            setMenuPos({ top: rect.bottom + 8, right: window.innerWidth - rect.right });
            setPanel("menu");
          }}
        >
          <KebabIcon />
        </ToolButton>
      </div>

      <DiffDrawer open={panel === "diff"} token={token} onClose={() => setPanel(null)} />

      {/* Overflow menu — Overlay for free Esc/focus handling; transparent
          backdrop so it reads as a menu, not a modal. */}
      <Overlay
        open={panel === "menu"}
        onClose={() => setPanel(null)}
        label="More actions"
        backdropLabel="Close menu"
        backdropClassName="bg-transparent"
        panelClassName="absolute w-52 overflow-hidden rounded-lg border border-line bg-sidebar shadow-2xl"
        panelStyle={{ top: menuPos.top, right: menuPos.right }}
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

function ToolButton({ label, dot, active, onClick, children }: {
  label: string; dot?: boolean; active?: boolean;
  onClick: (event: React.MouseEvent<HTMLButtonElement>) => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className={`relative flex h-9 w-9 items-center justify-center rounded-lg border transition-colors ${
        active
          ? "border-cyan-700/70 bg-cyan-950/40 text-cyan-300 shadow-[0_0_16px_rgba(34,211,238,0.08)]"
          : "border-line bg-zinc-900/80 text-zinc-500 hover:border-cyan-800/60 hover:text-cyan-300"
      }`}
    >
      {children}
      {dot && <span className="absolute right-1 top-1 h-1.5 w-1.5 rounded-full bg-cyan-400" aria-hidden="true" />}
    </button>
  );
}

// --- Workspace dock ----------------------------------------------------------

// Milestone BJ — one dock hosts the terminal and browser panes as tabs.
// Milestone BL — the dock is placeable VS Code style: a right side panel
// (drag-resizable width) or a bottom panel (drag-resizable height), toggled
// from the header and persisted. The terminal pane stays mounted while the
// dock is open (even on the browser tab) so switching tabs never drops the
// PTY socket; the browser pane is cheap and remounts per view.
export function WorkspaceDock({ tab, token, remote, position, onSelectTab, onTogglePosition, onClose }: {
  tab: DockTab | null;
  token: string;
  remote: boolean;
  position: DockPosition;
  onSelectTab: (tab: DockTab) => void;
  onTogglePosition: () => void;
  onClose: () => void;
}) {
  const [width, setWidth] = useState(() => {
    if (typeof window === "undefined") return 500;
    // jarvis.dockWidth, migrating the pre-BJ jarvis.terminalWidth value.
    const raw = window.localStorage.getItem("jarvis.dockWidth")
      ?? window.localStorage.getItem("jarvis.terminalWidth");
    return clampSize(raw ?? undefined, 320, 4000, 500);
  });
  const [height, setHeight] = useState(() => loadSize("jarvis.dockHeight", 180, 2000, 320));
  const [resizing, setResizing] = useState<"width" | "height" | null>(null);

  useEffect(() => {
    if (!resizing) return;
    const move = (event: PointerEvent) => {
      if (resizing === "width") {
        // Keep enough of the chat column usable while dragging wider.
        const max = Math.max(320, window.innerWidth - 420);
        setWidth(Math.max(320, Math.min(max, window.innerWidth - event.clientX)));
      } else {
        // Keep the transcript + composer usable while dragging taller.
        const max = Math.max(180, window.innerHeight - 260);
        setHeight(Math.max(180, Math.min(max, window.innerHeight - event.clientY)));
      }
    };
    const stop = () => setResizing(null);
    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", stop, { once: true });
    document.body.style.cursor = resizing === "width" ? "col-resize" : "row-resize";
    document.body.style.userSelect = "none";
    return () => {
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerup", stop);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    };
  }, [resizing]);

  useEffect(() => { saveSize("jarvis.dockWidth", width); }, [width]);
  useEffect(() => { saveSize("jarvis.dockHeight", height); }, [height]);

  if (tab === null) return null;
  // Defensive: remote origins have no terminal tab to select.
  const active = remote && tab === "terminal" ? "browser" : tab;
  const onRight = position === "right";

  return (
    <section
      aria-label="Workspace panel"
      className={`relative flex shrink-0 flex-col overflow-hidden bg-[#080a0f] ${
        onRight
          ? "h-full max-w-[85vw] border-l border-cyan-950/80 shadow-[-14px_0_40px_rgba(0,0,0,0.28)]"
          : "max-h-[75vh] w-full border-t border-cyan-950/80 shadow-[0_-14px_40px_rgba(0,0,0,0.28)]"
      }`}
      style={onRight ? { width } : { height }}
    >
      <button
        type="button"
        aria-label="Resize panel"
        onPointerDown={(event) => { event.preventDefault(); setResizing(onRight ? "width" : "height"); }}
        className={`group absolute z-10 ${
          onRight ? "inset-y-0 left-0 w-2 cursor-col-resize" : "inset-x-0 top-0 h-2 cursor-row-resize"
        }`}
      >
        <span
          className={`absolute rounded-full bg-zinc-700 transition-colors group-hover:bg-cyan-500 ${
            onRight ? "left-0.5 top-1/2 h-12 w-0.5 -translate-y-1/2" : "left-1/2 top-0.5 h-0.5 w-12 -translate-x-1/2"
          }`}
        />
      </button>
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-white/[0.07] bg-gradient-to-r from-[#0d1118] via-[#0b0e14] to-[#090b10] pl-3 pr-2">
        <div role="tablist" aria-label="Workspace panes" className="flex h-full min-w-0 items-center">
          {!remote && (
            <DockTabButton id="terminal" label="Terminal" active={active === "terminal"} onSelect={onSelectTab}>
              <TerminalIcon />
            </DockTabButton>
          )}
          <DockTabButton id="browser" label="Browser" active={active === "browser"} onSelect={onSelectTab}>
            <GlobeIcon />
          </DockTabButton>
        </div>
        <div className="flex shrink-0 items-center">
          <button
            onClick={onTogglePosition}
            aria-label={onRight ? "Move panel to bottom" : "Move panel to right"}
            title={onRight ? "Move panel to bottom" : "Move panel to right"}
            className="flex min-h-9 min-w-9 items-center justify-center rounded-md text-zinc-600 hover:bg-white/[0.05] hover:text-zinc-200"
          >
            {onRight ? <PanelBottomIcon /> : <PanelRightIcon />}
          </button>
          <button onClick={onClose} aria-label="Close panel" className="min-h-9 min-w-9 shrink-0 rounded-md text-zinc-600 hover:bg-white/[0.05] hover:text-zinc-200">✕</button>
        </div>
      </header>
      {!remote && (
        <div className={active === "terminal" ? "flex min-h-0 flex-1 flex-col" : "hidden"}>
          <TerminalPane token={token} visible={active === "terminal"} />
        </div>
      )}
      {active === "browser" && <BrowserPane token={token} />}
    </section>
  );
}

function DockTabButton({ id, label, active, onSelect, children }: {
  id: DockTab; label: string; active: boolean; onSelect: (tab: DockTab) => void; children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={() => onSelect(id)}
      className={`flex h-full shrink-0 items-center gap-2 border-b-2 px-3 font-hudmono text-[11px] font-medium uppercase tracking-[0.16em] transition-colors ${
        active ? "border-cyan-400 text-zinc-200" : "border-transparent text-zinc-600 hover:text-zinc-300"
      }`}
    >
      {children}
      {label}
    </button>
  );
}

// --- Terminal ---------------------------------------------------------------

function TerminalPane({ token, visible }: { token: string; visible: boolean }) {
  const hostRef = useRef<HTMLDivElement>(null);
  const socketRef = useRef<WebSocket | null>(null);
  const terminalRef = useRef<{ clear: () => void; focus: () => void } | null>(null);
  const [mode, setMode] = useState<"connecting" | "pty" | "fallback">("connecting");
  const [fallbackReason, setFallbackReason] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!hostRef.current) return;
    let disposed = false;
    let intentionalClose = false;
    let observer: ResizeObserver | null = null;
    const cleanupRef = { current: null as (() => void) | null };

    void Promise.all([import("@xterm/xterm"), import("@xterm/addon-fit")]).then(
      ([{ Terminal }, { FitAddon }]) => {
        if (disposed || !hostRef.current) return;
        // xterm measures glyphs itself, so it needs the real (build-hashed)
        // family name behind --font-term-mono, not the CSS variable.
        const loadedMono = getComputedStyle(document.documentElement)
          .getPropertyValue("--font-term-mono")
          .trim();
        const monoStack = "Menlo, Consolas, 'DejaVu Sans Mono', monospace";
        const terminal = new Terminal({
          allowTransparency: true,
          cursorBlink: true,
          cursorStyle: "bar",
          cursorWidth: 2,
          convertEol: false,
          fontFamily: loadedMono ? `${loadedMono}, ${monoStack}` : monoStack,
          fontSize: 14,
          fontWeight: "400",
          fontWeightBold: "600",
          letterSpacing: 0,
          lineHeight: 1.25,
          scrollback: 8000,
          theme: {
            background: "#080a0f",
            foreground: "#c9d1d9",
            cursor: "#67e8f9",
            cursorAccent: "#080a0f",
            selectionBackground: "#164e63aa",
            black: "#161b22",
            red: "#ff7b72",
            green: "#7ee787",
            yellow: "#d29922",
            blue: "#79c0ff",
            magenta: "#d2a8ff",
            cyan: "#56d4dd",
            white: "#b1bac4",
            brightBlack: "#6e7681",
            brightRed: "#ffa198",
            brightGreen: "#aff5b4",
            brightYellow: "#e3b341",
            brightBlue: "#a5d6ff",
            brightMagenta: "#e2c5ff",
            brightCyan: "#b3f0ff",
            brightWhite: "#f0f6fc",
          },
        });
        terminalRef.current = terminal;
        const fit = new FitAddon();
        terminal.loadAddon(fit);
        terminal.attachCustomKeyEventHandler((event) => {
          if (event.key === "Escape") event.stopPropagation();
          return true;
        });
        terminal.open(hostRef.current);
        fit.fit();
        terminal.focus();
        // If the webfont lands after open(), remeasure so cells match it.
        void document.fonts.ready.then(() => { if (!disposed) fit.fit(); });

        const socket = new WebSocket(
          `${apiBase().replace(/^http/, "ws")}/workspace/terminal?token=${encodeURIComponent(token)}`
        );
        socketRef.current = socket;
        socket.addEventListener("open", () => {
          if (disposed) return;
          setMode("pty");
          fit.fit();
          socket.send(JSON.stringify({ resize: true, cols: terminal.cols, rows: terminal.rows }));
          terminal.focus();
        });
        socket.addEventListener("message", (event) => terminal.write(String(event.data)));
        socket.addEventListener("close", () => {
          if (disposed || intentionalClose) return;
          setFallbackReason("Interactive terminal unavailable or disconnected.");
          setMode("fallback");
        });
        const inputDisposable = terminal.onData((input) => {
          if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ input }));
        });
        observer = new ResizeObserver(() => {
          // Skip refits while the pane is display:none (browser tab active) —
          // fitting a zero-size box would collapse the PTY to minimum cols.
          if (disposed || !hostRef.current || hostRef.current.clientWidth === 0) return;
          fit.fit();
          if (socket.readyState === WebSocket.OPEN) {
            socket.send(JSON.stringify({ resize: true, cols: terminal.cols, rows: terminal.rows }));
          }
        });
        observer.observe(hostRef.current);

        const previousCleanup = cleanupRef.current;
        cleanupRef.current = () => {
          previousCleanup?.();
          intentionalClose = true;
          observer?.disconnect();
          inputDisposable.dispose();
          socket.close();
          terminal.dispose();
          terminalRef.current = null;
        };
      },
      () => {
        if (!disposed) {
          setFallbackReason("Terminal component could not load.");
          setMode("fallback");
        }
      }
    );

    setMode("connecting");
    return () => {
      disposed = true;
      cleanupRef.current?.();
      observer?.disconnect();
      socketRef.current = null;
    };
  }, [token, attempt]);

  // Returning from the browser tab: put the caret back in the shell.
  useEffect(() => {
    if (visible) terminalRef.current?.focus();
  }, [visible]);

  const kill = () => {
    const socket = socketRef.current;
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ kill: true }));
  };

  return (
    <>
      <div className="flex h-8 shrink-0 items-center justify-between border-b border-white/[0.05] pl-4 pr-2">
        <div className="flex min-w-0 items-center gap-2">
          <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${mode === "pty" ? "bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.8)]" : mode === "connecting" ? "animate-pulse bg-amber-400" : "bg-red-400"}`} />
          <p className="truncate font-hudmono text-[10px] text-zinc-600">
            {mode === "pty" ? "LOCAL SHELL · SESSION PERSISTENT" : mode === "connecting" ? "CONNECTING TO PTY" : "RESTRICTED COMMAND MODE"}
          </p>
        </div>
        {mode === "pty" && (
          <div className="flex shrink-0 items-center gap-0.5">
            <button
              onClick={() => { terminalRef.current?.clear(); terminalRef.current?.focus(); }}
              className="rounded-md px-2 py-1 font-hudmono text-[10px] uppercase tracking-wider text-zinc-600 hover:bg-white/[0.05] hover:text-zinc-300"
            >
              Clear
            </button>
            <button onClick={kill} className="rounded-md px-2 py-1 font-hudmono text-[10px] uppercase tracking-wider text-zinc-600 hover:bg-red-950/40 hover:text-red-300">
              Kill
            </button>
          </div>
        )}
      </div>
      {mode === "fallback" ? (
        <OneShotTerminal
          token={token}
          reason={fallbackReason}
          onRetry={() => {
            setMode("connecting");
            setAttempt((value) => value + 1);
          }}
        />
      ) : (
        <div className="terminal-stage relative min-h-0 flex-1 bg-[radial-gradient(circle_at_70%_0%,rgba(8,145,178,0.055),transparent_38%),#080a0f] px-3 py-2 sm:px-4">
          <div ref={hostRef} className="h-full w-full" aria-label="Interactive terminal" />
          {mode === "connecting" && (
            <p className="pointer-events-none absolute inset-x-0 top-1/2 text-center font-hudmono text-xs text-zinc-600">Starting shell…</p>
          )}
        </div>
      )}
    </>
  );
}

function OneShotTerminal({ token, reason, onRetry }: { token: string; reason: string; onRetry: () => void }) {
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
  useEffect(() => { if (!busy) inputRef.current?.focus(); }, [busy]);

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

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center justify-between border-b border-line px-4 py-2">
        <p className="truncate font-hudmono text-xs text-amber-300">{reason} {cwd ?? ""}</p>
        <button onClick={onRetry} className="min-h-9 shrink-0 rounded-lg px-3 text-xs text-zinc-400 hover:bg-zinc-800 hover:text-white">Retry PTY</button>
      </div>
      <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto bg-black/40 p-4 font-termmono text-[13px] leading-relaxed">
        {entries.length === 0 && (
          <p className="text-zinc-600">One command at a time through Jarvis&apos;s restricted shell executor. Local connections only.</p>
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
          className="field-calm min-h-11 w-full min-w-0 flex-1 bg-transparent font-termmono text-sm text-zinc-100 outline-none placeholder:text-zinc-700"
        />
        <button
          type="submit"
          disabled={busy || !input.trim()}
          className="min-h-11 rounded-lg border border-line bg-zinc-900 px-3 text-xs text-zinc-300 transition-colors hover:bg-zinc-800 disabled:opacity-40"
        >
          Run
        </button>
      </form>
    </div>
  );
}

// --- Browser view -----------------------------------------------------------

// Read-only view of what the browser-automation tools see, as a dock pane.
// Mounted only while its tab is active, so polling stops on switch/close.
function BrowserPane({ token }: { token: string }) {
  const [state, setState] = useState<BrowserState | null>(null);

  const refresh = useCallback(async () => {
    try {
      setState(await getBrowserState(token));
    } catch {
      setState({ active: false, error: "Could not reach the backend." });
    }
  }, [token]);

  // Fetch on mount, then poll — the agent may be mid-browse.
  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 4000);
    return () => clearInterval(timer);
  }, [refresh]);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex h-8 shrink-0 items-center gap-2 border-b border-white/[0.05] px-4">
        <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${state?.active ? "bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.8)]" : "bg-zinc-600"}`} />
        <p className="truncate font-hudmono text-[10px] text-zinc-600">
          {state?.active ? state.url : "AGENT BROWSER · READ-ONLY"}
        </p>
      </div>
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
    </div>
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

function PanelRightIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-4 w-4" aria-hidden="true">
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M14 4v16" />
    </svg>
  );
}

function PanelBottomIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-4 w-4" aria-hidden="true">
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M3 14h18" />
    </svg>
  );
}
