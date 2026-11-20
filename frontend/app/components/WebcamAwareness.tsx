"use client";

import { useEffect, useRef, useState } from "react";

/** Local-only visual room signal. No frame leaves the browser. */
export default function WebcamAwareness() {
  const video = useRef<HTMLVideoElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [active, setActive] = useState(false);
  const [brightness, setBrightness] = useState<number | null>(null);
  const [error, setError] = useState("");

  async function start() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user", width: { ideal: 640 }, height: { ideal: 360 } }, audio: false });
      if (video.current) { video.current.srcObject = stream; await video.current.play(); }
      setActive(true); setError("");
    } catch { setError("Camera permission was not granted or no webcam is available."); }
  }
  function stop() {
    const stream = video.current?.srcObject as MediaStream | null;
    stream?.getTracks().forEach((track) => track.stop());
    if (video.current) video.current.srcObject = null;
    setActive(false); setBrightness(null);
  }
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => {
      const source = video.current, target = canvas.current;
      if (!source || !target || !source.videoWidth) return;
      target.width = 32; target.height = 18;
      const context = target.getContext("2d", { willReadFrequently: true });
      if (!context) return;
      context.drawImage(source, 0, 0, target.width, target.height);
      const pixels = context.getImageData(0, 0, target.width, target.height).data;
      let total = 0;
      for (let i = 0; i < pixels.length; i += 4) total += 0.2126 * pixels[i] + 0.7152 * pixels[i + 1] + 0.0722 * pixels[i + 2];
      setBrightness(Math.round(total / (pixels.length / 4)));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [active]);
  useEffect(() => stop, []);
  const label = brightness === null ? "Camera off" : brightness < 45 ? "Room looks dark" : brightness < 120 ? "Room is dim" : "Room looks lit";
  return <section className="surface-card p-5"><div className="flex items-start justify-between gap-3"><div><p className="font-hudmono text-[10px] uppercase tracking-[0.18em] text-cyan-400">Local webcam awareness</p><p className="mt-1 text-xs text-zinc-500">Frames stay on this PC; only local brightness is measured.</p></div><button onClick={() => active ? stop() : void start()} className="rounded border border-cyan-900/60 px-3 py-2 text-xs text-cyan-200">{active ? "Stop camera" : "Start camera"}</button></div>{error && <p className="mt-3 text-xs text-amber-300">{error}</p>}<div className="mt-4 grid gap-3 sm:grid-cols-[1.3fr_1fr]"><div className="overflow-hidden rounded-lg bg-black"><video ref={video} muted playsInline className={`aspect-video w-full object-cover ${active ? "block" : "hidden"}`} /><div className={active ? "hidden" : "flex aspect-video items-center justify-center text-xs text-zinc-600"}>Camera preview is off</div></div><div className="rounded-lg border border-line p-3"><p className="text-sm text-zinc-200">{label}</p>{brightness !== null && <><p className="mt-2 text-3xl text-cyan-300">{brightness}<span className="text-sm text-zinc-500"> / 255</span></p><p className="mt-2 text-[10px] text-zinc-500">This is ambient image brightness, not a definitive device state.</p></>}</div></div><canvas ref={canvas} className="hidden" /></section>;
}
