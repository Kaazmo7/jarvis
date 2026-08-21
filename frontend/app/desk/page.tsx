"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import WebcamAwareness from "@/app/components/WebcamAwareness";
import { applyOrganizer, controlMedia, controlRoomLight, getDeskSnapshot, getMediaStatus, getOrganizerPlan, getRoomLights, getScheduled, getSkillCatalog, installStarterSkill, playMediaPlaylist, RoomLight, ScheduledResponse, setMediaVolume, setRoomLightBrightness, DeskSnapshot, MediaStatus, OrganizerFile, SkillCatalog } from "@/lib/api";

function timeNow() {
  return new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** A deliberately quiet, touch-friendly status view for a spare monitor. */
export default function DeskPage() {
  const [now, setNow] = useState(timeNow());
  const [token, setToken] = useState<string | null>(null);
  const [lights, setLights] = useState<RoomLight[]>([]);
  const [scheduled, setScheduled] = useState<ScheduledResponse | null>(null);
  const [snapshot, setSnapshot] = useState<DeskSnapshot | null>(null);
  const [media, setMedia] = useState<MediaStatus | null>(null);
  const [organizerFiles, setOrganizerFiles] = useState<OrganizerFile[]>([]);
  const [skillCatalog, setSkillCatalog] = useState<SkillCatalog | null>(null);
  const [quiet, setQuiet] = useState(false);
  const [error, setError] = useState("");

  const refresh = useCallback(async (auth: string) => {
    try {
      const [room, upcoming, desk, mediaStatus] = await Promise.all([getRoomLights(auth), getScheduled(auth), getDeskSnapshot(auth), getMediaStatus(auth)]);
      setLights(room.lights);
      setScheduled(upcoming);
      setSnapshot(desk);
      setMedia(mediaStatus);
      getOrganizerPlan(auth).then((plan) => setOrganizerFiles(plan.files)).catch(() => {});
      getSkillCatalog(auth).then(setSkillCatalog).catch(() => {});
      setError("");
    } catch {
      setError("Jarvis is reconnecting. This display will retry automatically.");
    }
  }, []);

  useEffect(() => {
    const auth = localStorage.getItem("token");
    setToken(auth);
    if (auth) void refresh(auth);
    const clock = window.setInterval(() => setNow(timeNow()), 1000);
    const poll = auth ? window.setInterval(() => void refresh(auth), 15_000) : 0;
    return () => { window.clearInterval(clock); if (poll) window.clearInterval(poll); };
  }, [refresh]);

  async function toggle(light: RoomLight) {
    if (!token || !light.available) return;
    await controlRoomLight(light.id, light.state === "on" ? "off" : "on", token);
    await refresh(token);
  }

  async function dim(light: RoomLight, level: number) {
    if (!token || !light.available) return;
    await setRoomLightBrightness(light.id, level, token);
    await refresh(token);
  }

  async function fullscreen() {
    if (!document.fullscreenElement) await document.documentElement.requestFullscreen();
    else await document.exitFullscreen();
  }

  const activeTimers = scheduled?.timers ?? [];
  return (
    <main className={`min-h-dvh bg-app-bg p-5 text-zinc-100 transition-opacity sm:p-10 ${quiet ? "opacity-70" : ""}`}>
      <header className="mx-auto flex max-w-6xl items-start justify-between gap-4">
        <div><p className="font-hudmono text-xs uppercase tracking-[0.3em] text-cyan-400">Jarvis desk display</p><h1 className="mt-3 text-5xl font-light tracking-tight sm:text-7xl">{now}</h1><p className="mt-2 text-zinc-500">{new Date().toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}</p></div>
        <div className="flex gap-2"><button onClick={() => setQuiet((value) => !value)} className="rounded-lg border border-line px-3 py-2 text-xs text-zinc-300 hover:border-cyan-700">{quiet ? "Exit quiet" : "Quiet hours"}</button><button onClick={() => void fullscreen()} className="rounded-lg border border-line px-3 py-2 text-xs text-zinc-300 hover:border-cyan-700">Fullscreen</button><Link href="/" className="rounded-lg border border-line px-3 py-2 text-xs text-zinc-300 hover:border-cyan-700">Dashboard</Link></div>
      </header>
      {error && <p className="mx-auto mt-6 max-w-6xl rounded-lg border border-amber-900/50 bg-amber-950/20 p-3 text-sm text-amber-200">{error}</p>}
      {!token && <p className="mx-auto mt-6 max-w-6xl rounded-lg border border-amber-900/50 bg-amber-950/20 p-3 text-sm text-amber-200">Sign in on the main Jarvis dashboard to use this display.</p>}
      <section className="mx-auto mt-8 grid max-w-6xl gap-3 sm:grid-cols-3">{[["Weather", snapshot?.weather], ["Now playing", snapshot?.now_playing], ["Room presence", snapshot?.presence ? `${snapshot.presence.name}: ${snapshot.presence.state}` : "No compatible sensor"]].map(([label, value]) => <div key={label} className="surface-card p-4"><p className="font-hudmono text-[10px] uppercase tracking-[0.18em] text-cyan-400">{label}</p><p className="mt-2 line-clamp-2 text-sm text-zinc-300">{value || "Checking…"}</p></div>)}</section>
      <section className="mx-auto mt-5 max-w-6xl rounded-xl border border-line bg-surface p-4"><div className="flex flex-wrap items-center gap-3"><div className="min-w-0 flex-1"><p className="font-hudmono text-[10px] uppercase tracking-[0.18em] text-cyan-400">Media + game companion</p><div className="mt-2 flex items-center gap-3">{media?.spotify.track?.artwork && <img src={media.spotify.track.artwork} alt="Album artwork" className="h-12 w-12 rounded object-cover"/>}<div><p className="truncate text-sm text-zinc-300">{media?.spotify.track ? `${media.spotify.track.name} — ${media.spotify.track.artists}` : media?.spotify.error || "Checking Spotify…"}</p><p className="mt-1 text-[10px] text-zinc-500">{media?.apps.length ? `Running: ${media.apps.join(", ")}` : "Steam and Discord not detected"}</p></div></div></div>{(["resume", "pause", "next"] as const).map((action) => <button key={action} onClick={() => token && controlMedia(action, token).then(() => refresh(token))} className="rounded border border-cyan-900/60 px-3 py-2 text-xs text-cyan-200">{action}</button>)}</div>{media?.spotify.configured && <div className="mt-4"><label className="text-[10px] text-zinc-500">Spotify volume {media.spotify.volume ?? "?"}%</label><input type="range" min="0" max="100" value={media.spotify.volume ?? 50} onChange={(e) => token && void setMediaVolume(Number(e.target.value), token)} className="ml-3 accent-cyan-400"/></div>}<div className="mt-4 grid gap-3 sm:grid-cols-2"><div><p className="text-[10px] uppercase tracking-wider text-zinc-500">Queue</p>{media?.queue.length ? media.queue.map((item, index) => <p key={index} className="mt-1 truncate text-xs text-zinc-400">{item.name} — {item.artists}</p>) : <p className="mt-1 text-xs text-zinc-600">Queue unavailable</p>}</div><div><p className="text-[10px] uppercase tracking-wider text-zinc-500">Playlists</p><div className="mt-1 flex flex-wrap gap-1">{media?.playlists.map((playlist) => <button key={playlist.uri} onClick={() => token && void playMediaPlaylist(playlist.uri, token).then(() => refresh(token))} className="rounded border border-line px-2 py-1 text-xs text-zinc-400">{playlist.name}</button>)}</div></div></div></section>
      <section className="mx-auto mt-5 grid max-w-6xl gap-5 lg:grid-cols-[1.4fr_1fr]">
        <div className="surface-card p-5 sm:p-7"><p className="font-hudmono text-xs uppercase tracking-[0.22em] text-cyan-400">Room lights</p><div className="mt-5 grid gap-3 sm:grid-cols-2">{lights.length ? lights.map((light) => <div key={light.id} className={`rounded-xl border p-4 ${light.state === "on" ? "border-cyan-700/60 bg-cyan-950/30" : "border-line bg-black/10"}`}><button onClick={() => void toggle(light)} className="flex w-full items-center justify-between text-left"><span className="text-lg">{light.name}</span><span className={light.state === "on" ? "text-cyan-300" : "text-zinc-500"}>{light.state === "on" ? "ON" : "OFF"}</span></button>{light.state === "on" && <div className="mt-4 flex gap-2">{[25, 60, 100].map((value) => <button key={value} onClick={() => void dim(light, value)} className="rounded border border-cyan-900/60 px-2 py-1 text-xs text-cyan-200">{value}%</button>)}</div>}</div>) : <p className="text-zinc-500">No Home Assistant lights available.</p>}</div></div>
        <div className="surface-card p-5 sm:p-7"><p className="font-hudmono text-xs uppercase tracking-[0.22em] text-cyan-400">Upcoming</p><div className="mt-5 space-y-3">{activeTimers.length ? activeTimers.map((timer) => <div key={timer.id} className="rounded-lg border border-line p-3"><p className="text-sm">{timer.label || "Timer"}</p><p className="mt-1 text-xs text-zinc-500">Ends {new Date(timer.ends_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</p></div>) : <p className="text-zinc-500">No active timers.</p>}{(scheduled?.reminders ?? []).slice(0, 3).map((reminder) => <div key={reminder.id} className="rounded-lg border border-line p-3"><p className="text-sm">{reminder.message}</p><p className="mt-1 text-xs text-zinc-500">{new Date(reminder.fire_at).toLocaleString()}</p></div>)}{snapshot?.calendar && <div className="rounded-lg border border-line p-3"><p className="text-[10px] uppercase tracking-wider text-zinc-500">Calendar today</p><p className="mt-1 line-clamp-3 text-xs text-zinc-300">{snapshot.calendar}</p></div>}</div></div>
      </section>
      <div className="mx-auto mt-5 max-w-6xl"><WebcamAwareness /></div>
      <section className="surface-card mx-auto mt-5 max-w-6xl p-5"><div className="flex items-center justify-between"><div><p className="font-hudmono text-[10px] uppercase tracking-[0.18em] text-cyan-400">Downloads organizer</p><p className="mt-1 text-xs text-zinc-500">Review before moving files into Downloads/Jarvis Organized.</p></div><button onClick={() => token && applyOrganizer(organizerFiles.map((file) => file.name), token).then(() => refresh(token))} disabled={!organizerFiles.length} className="rounded border border-cyan-900/60 px-3 py-2 text-xs text-cyan-200 disabled:opacity-40">Organize {organizerFiles.length} files</button></div><div className="mt-3 flex flex-wrap gap-2">{organizerFiles.slice(0, 12).map((file) => <span key={file.name} className="rounded border border-line px-2 py-1 text-[10px] text-zinc-400">{file.name} → {file.category}</span>)}{!organizerFiles.length && <p className="text-xs text-zinc-600">No Downloads files ready to organize.</p>}</div></section>
      <section className="surface-card mx-auto mt-5 max-w-6xl p-5"><p className="font-hudmono text-[10px] uppercase tracking-[0.18em] text-cyan-400">Local skills catalog</p><p className="mt-1 text-xs text-zinc-500">Install reusable local procedures; invoke them in chat with /skill-name.</p><div className="mt-3 flex flex-wrap gap-2">{skillCatalog?.starters.map((skill) => <button key={skill.name} disabled={skill.installed} onClick={() => token && installStarterSkill(skill.name, token).then(() => refresh(token))} className="rounded border border-line px-3 py-2 text-left text-xs text-zinc-300 disabled:opacity-40"><span className="block text-cyan-300">{skill.installed ? "✓ " : "+ "}{skill.name}</span><span className="mt-1 block text-[10px] text-zinc-500">{skill.description}</span></button>)}</div>{skillCatalog?.installed.length ? <p className="mt-3 text-xs text-zinc-500">Installed: {skillCatalog.installed.map((skill) => `/${skill.name}`).join(", ")}</p> : null}</section>
    </main>
  );
}
