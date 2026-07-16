"use client";

import Link from "next/link";
import type { SetupStatus } from "@/lib/api";
import Overlay from "@/app/components/Overlay";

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

type Props = {
  open: boolean;
  onClose: () => void;
  setupStatus: SetupStatus | null;
  // Chat passes this to send an example; without it (Settings) the examples
  // render as plain text instead of pretending to be tappable.
  onTry?: (example: string) => void;
  busy?: boolean;
};

export default function HelpModal({ open, onClose, setupStatus, onTry, busy = false }: Props) {
  return (
    <Overlay
      open={open}
      onClose={onClose}
      labelledBy="help-title"
      backdropLabel="Close help"
      className="flex items-center justify-center p-4 backdrop-blur-sm"
      backdropClassName="bg-black/70"
      panelClassName="surface-card relative max-h-[80vh] w-full max-w-lg space-y-4 overflow-y-auto p-5 shadow-2xl"
    >
      <div className="flex items-center justify-between">
        <h2 id="help-title" className="text-base font-medium text-zinc-100">What Jarvis can do</h2>
        <button
          onClick={onClose}
          aria-label="Close help"
          className="min-h-11 min-w-11 rounded-lg text-zinc-500 transition-colors hover:bg-zinc-800 hover:text-zinc-200"
        >
          ✕
        </button>
      </div>
      <p className="text-xs text-zinc-500">
        {onTry ? "Tap an example to try it — or just talk to Jarvis naturally." : "Some examples — just talk to Jarvis naturally."}
      </p>
      <div className="space-y-3">
        {HELP_CATEGORIES.map((cat) => (
          <div key={cat.title} className="space-y-1.5">
            <p className="text-[10px] font-medium uppercase tracking-wider text-zinc-500">
              {cat.title}
              {cat.configured && setupStatus !== null && !cat.configured(setupStatus) && (
                <Link href="/settings" className="ml-2 normal-case text-amber-400/80 hover:text-amber-300 underline">
                  · needs setup
                </Link>
              )}
            </p>
            <div className="flex flex-wrap gap-1.5">
              {cat.examples.map((ex) =>
                onTry ? (
                  <button
                    key={ex}
                    onClick={() => { onClose(); onTry(ex); }}
                    disabled={busy}
                    className="min-h-11 rounded-lg border border-line bg-zinc-900 px-2.5 py-1.5 text-[11px] text-zinc-300 transition-colors hover:bg-zinc-800 disabled:opacity-40"
                  >
                    {ex}
                  </button>
                ) : (
                  <span
                    key={ex}
                    className="rounded-lg border border-line bg-zinc-900 px-2.5 py-1.5 text-[11px] text-zinc-400"
                  >
                    {ex}
                  </span>
                )
              )}
            </div>
          </div>
        ))}
      </div>
      <p className="text-[10px] leading-relaxed text-zinc-600">
        Also: voice (say “hey jarvis” once voice is set up), image questions (attach a photo), and more in Settings.
        For anything that changes your computer or sends something, Jarvis asks for your approval first.
      </p>
    </Overlay>
  );
}
