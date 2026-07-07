"use client";
import { useEffect, useRef } from "react";

type OrbState = "idle" | "thinking" | "speaking" | "listening";

interface Props {
  state: OrbState;
  analyser: AnalyserNode | null;
  size?: number;
}

// [radius, angularSpeed (rad/frame), dashOn, dashOff, opacity]
// Negative speed = counter-clockwise.
const RINGS: [number, number, number, number, number][] = [
  [ 42,  0.005,  10,  6,  0.95],  // A — inner dashed, CW
  [ 60, -0.003,  14, 10,  0.75],  // B — dashed, CCW; base radius for freq bars
  [ 80,  0.002,   0,  0,  0.50],  // C — solid; chasing arcs in "thinking"
  [102, -0.0013, 22, 14,  0.40],  // D — compass ticks
  [122,  0.0007,  5, 38,  0.30],  // E — sparse outer accent
];

// 20 ambient particles, pre-computed so they don't shift between renders.
// Golden-angle spread ensures even distribution without clumping.
const PARTICLES = Array.from({ length: 20 }, (_, i) => ({
  r:     88 + ((i * 17) % 40),
  angle: (i * 137.508 * Math.PI) / 180,
  speed: ((i % 2 === 0 ? 1 : -1) * (0.0002 + (i % 5) * 0.00008)),
  size:  1 + (i % 3) * 0.5,
  alpha: 0.25 + (i % 4) * 0.1,
}));

const SPEED: Record<OrbState, number> = {
  idle:      1,
  thinking:  3,
  speaking:  0.6,
  listening: 1.8,
};

// Per-frame easing rate for state blends and rotation speed — low enough
// that idle ↔ thinking ↔ speaking crossfade instead of snapping.
const EASE = 0.045;

export default function JarvisOrb({ state, analyser, size = 200 }: Props) {
  const canvasRef       = useRef<HTMLCanvasElement>(null);
  const rafRef          = useRef<number>(0);
  const tRef            = useRef(0);
  const ringAngles      = useRef(RINGS.map(() => 0));
  const particleAngles  = useRef(PARTICLES.map((p) => p.angle));
  // Extra rotating layers accumulate incrementally (not t × speed) so a
  // changing speed multiplier never kicks their angle.
  const layerAngles     = useRef({ sweep: 0, gauge: 0, seg1: 0, seg2: 0, ripple: 0 });
  const speedRef        = useRef(SPEED.idle);
  const blendRef        = useRef({ thinking: 0, speaking: 0, listening: 0 });
  const levelRef        = useRef(0);
  // Last audio data, kept so bars/scope decay away instead of vanishing
  // the instant the analyser is disconnected.
  const freqRef         = useRef<Uint8Array<ArrayBuffer>>(new Uint8Array(0));
  const timeRef         = useRef<Uint8Array<ArrayBuffer>>(new Uint8Array(0));

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const dpr = window.devicePixelRatio || 1;
    canvas.width  = size * dpr;
    canvas.height = size * dpr;
    canvas.style.width  = `${size}px`;
    canvas.style.height = `${size}px`;

    const ctx = canvas.getContext("2d")!;
    // Draw in a fixed 260-unit space scaled to the canvas size, so the full
    // ring assembly (max radius ~128) is visible instead of clipped at corners.
    ctx.scale((size / 260) * dpr, (size / 260) * dpr);

    const cx = 130;
    const cy = 130;

    function draw() {
      tRef.current += 1;
      const t = tRef.current;

      // — ease state blends and rotation speed toward their targets —
      const b = blendRef.current;
      b.thinking  += ((state === "thinking"  ? 1 : 0) - b.thinking)  * EASE;
      b.speaking  += ((state === "speaking"  ? 1 : 0) - b.speaking)  * EASE;
      b.listening += ((state === "listening" ? 1 : 0) - b.listening) * EASE;
      speedRef.current += (SPEED[state] - speedRef.current) * EASE;
      const mult = speedRef.current;

      const la = layerAngles.current;
      la.sweep  += 0.006  * mult;
      la.gauge  -= 0.0008 * mult;
      la.seg1   += 0.004  * mult;
      la.seg2   -= 0.0025 * mult;
      la.ripple += 0.5    * mult;

      // — capture or decay audio data —
      if (analyser) {
        const N = analyser.frequencyBinCount;
        if (freqRef.current.length !== N) {
          freqRef.current = new Uint8Array(N);
          timeRef.current = new Uint8Array(N).fill(128);
        }
        if (state === "speaking")  analyser.getByteFrequencyData(freqRef.current);
        if (state === "listening") analyser.getByteTimeDomainData(timeRef.current);
      }
      const freq = freqRef.current;
      const time = timeRef.current;
      if (state !== "speaking")  for (let i = 0; i < freq.length; i++) freq[i] = Math.round(freq[i] * 0.88);
      if (state !== "listening") for (let i = 0; i < time.length; i++) time[i] = 128 + Math.round((time[i] - 128) * 0.88);

      // Voice energy sits in the low bins; the overall level drives the
      // uniform core/ring/whole-orb pulse.
      const usable = Math.floor(freq.length * 0.6);
      let level = 0;
      if (usable > 0) {
        let sum = 0;
        for (let i = 0; i < usable; i++) sum += freq[i];
        level = sum / usable / 255;
      }
      levelRef.current += (level - levelRef.current) * 0.3;
      const speakLevel = levelRef.current;

      ctx.clearRect(0, 0, 260, 260);

      // — whole hologram breathes with the voice —
      ctx.save();
      const breathe = 1 + b.speaking * speakLevel * 0.07;
      ctx.translate(cx, cy);
      ctx.scale(breathe, breathe);
      ctx.translate(-cx, -cy);

      // — radar sweep wedge (slow rotating sector, like a scanning pass) —
      const sweepGrad = ctx.createRadialGradient(cx, cy, 20, cx, cy, 118);
      sweepGrad.addColorStop(0, "rgba(0,210,255,0.10)");
      sweepGrad.addColorStop(1, "rgba(0,210,255,0)");
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.arc(cx, cy, 118, la.sweep, la.sweep + 0.7);
      ctx.closePath();
      ctx.fillStyle = sweepGrad;
      ctx.fill();

      // — expanding energy ripples —
      for (let k = 0; k < 2; k++) {
        const phase = ((la.ripple + k * 90) % 180) / 180;
        const rr    = 30 + phase * 85;
        ctx.beginPath();
        ctx.arc(cx, cy, rr, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(0,220,255,${0.22 * (1 - phase)})`;
        ctx.lineWidth = 1.5 * (1 - phase) + 0.5;
        ctx.stroke();
      }

      // — particles —
      PARTICLES.forEach((p, i) => {
        particleAngles.current[i] += p.speed * mult;
        const px = cx + p.r * Math.cos(particleAngles.current[i]);
        const py = cy + p.r * Math.sin(particleAngles.current[i]);
        ctx.beginPath();
        ctx.arc(px, py, p.size, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(0,200,255,${p.alpha})`;
        ctx.fill();
      });

      // — rings —
      RINGS.forEach(([r, speed, dashOn, dashOff, opacity], idx) => {
        ringAngles.current[idx] += speed * mult;
        const angle = ringAngles.current[idx];

        ctx.save();
        ctx.translate(cx, cy);
        ctx.rotate(angle);
        // Soft bloom on the ring strokes.
        ctx.shadowColor = "rgba(0,210,255,0.55)";
        ctx.shadowBlur = 6;

        // Ring C crossfades between its solid circle and three chasing arcs
        // as the thinking blend moves, instead of flipping between them.
        if (idx === 2 && b.thinking > 0.01) {
          for (let k = 0; k < 3; k++) {
            const start = k * ((2 * Math.PI) / 3);
            ctx.beginPath();
            ctx.arc(0, 0, r, start, start + 0.5);
            ctx.strokeStyle = `rgba(0,220,255,${0.9 * b.thinking})`;
            ctx.lineWidth = 2;
            ctx.stroke();
          }
        }
        const fade = idx === 2 ? 1 - b.thinking : 1;
        if (fade > 0.01) {
          // Outer rings shift toward deeper blue for holographic depth.
          const color = idx >= 3 ? "0,160,255" : "0,210,255";
          if (dashOn > 0) ctx.setLineDash([dashOn, dashOff]);
          ctx.beginPath();
          ctx.arc(0, 0, r, 0, Math.PI * 2);
          ctx.strokeStyle = `rgba(${color},${opacity * fade})`;
          ctx.lineWidth = 1;
          ctx.stroke();
          ctx.setLineDash([]);
        }

        ctx.restore();

        // Compass tick marks on ring D (idx 3)
        if (idx === 3) {
          for (let k = 0; k < 4; k++) {
            const a     = angle + (k * Math.PI) / 2;
            const inner = r - 6;
            const outer = r + 6;
            ctx.beginPath();
            ctx.moveTo(cx + inner * Math.cos(a), cy + inner * Math.sin(a));
            ctx.lineTo(cx + outer * Math.cos(a), cy + outer * Math.sin(a));
            ctx.strokeStyle = "rgba(0,220,255,0.7)";
            ctx.lineWidth = 1.5;
            ctx.stroke();
          }
        }
      });

      // — heavy segmented reactor arcs (the mechanical Stark layer) —
      ctx.save();
      ctx.shadowColor = "rgba(0,210,255,0.7)";
      ctx.shadowBlur = 8;
      for (let k = 0; k < 3; k++) {
        const start = la.seg1 + k * ((2 * Math.PI) / 3);
        ctx.beginPath();
        ctx.arc(cx, cy, 51, start, start + 0.9);
        ctx.strokeStyle = "rgba(0,215,255,0.6)";
        ctx.lineWidth = 3.5;
        ctx.stroke();
      }
      for (let k = 0; k < 5; k++) {
        const start = la.seg2 + k * ((2 * Math.PI) / 5);
        ctx.beginPath();
        ctx.arc(cx, cy, 112, start, start + 0.55);
        ctx.strokeStyle = "rgba(0,170,255,0.45)";
        ctx.lineWidth = 2.5;
        ctx.stroke();
      }
      ctx.restore();

      // — gauge ticks (60 fine ticks at r=92, every 5th longer — Stark dial) —
      for (let k = 0; k < 60; k++) {
        const a     = la.gauge + (k * Math.PI * 2) / 60;
        const major = k % 5 === 0;
        const inner = 92 - (major ? 4 : 2);
        const outer = 92 + (major ? 4 : 2);
        ctx.beginPath();
        ctx.moveTo(cx + inner * Math.cos(a), cy + inner * Math.sin(a));
        ctx.lineTo(cx + outer * Math.cos(a), cy + outer * Math.sin(a));
        ctx.strokeStyle = major ? "rgba(0,220,255,0.55)" : "rgba(0,210,255,0.25)";
        ctx.lineWidth = 1;
        ctx.stroke();
      }

      // — speaking bars: interleave bins around the full circle and blend
      //   with the overall level so the whole ring pulses uniformly; the
      //   speaking blend scales them in and out smoothly —
      if (b.speaking > 0.02 && usable > 0) {
        const BARS   = 64;
        const BASE_R = RINGS[1][0];
        ctx.save();
        ctx.shadowColor = "rgba(0,220,255,0.8)";
        ctx.shadowBlur = 6;
        for (let i = 0; i < BARS; i++) {
          const bin    = (i * 13) % usable;
          const amp    = (0.45 * speakLevel + 0.55 * (freq[bin] / 255)) * b.speaking;
          const barLen = 3 + amp * 45;
          const bright = Math.round(55 + amp * 45);
          const a      = (i / BARS) * Math.PI * 2 - Math.PI / 2;
          ctx.beginPath();
          ctx.moveTo(cx + BASE_R * Math.cos(a), cy + BASE_R * Math.sin(a));
          ctx.lineTo(cx + (BASE_R + barLen) * Math.cos(a), cy + (BASE_R + barLen) * Math.sin(a));
          ctx.strokeStyle = `hsla(190,100%,${bright}%,${0.35 + 0.65 * b.speaking})`;
          ctx.lineWidth = 2;
          ctx.stroke();
        }
        // Uniform breathing ring driven by the overall voice level.
        ctx.beginPath();
        ctx.arc(cx, cy, BASE_R + 10 + speakLevel * 34, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(0,225,255,${(0.2 + speakLevel * 0.55) * b.speaking})`;
        ctx.lineWidth = 1.5 + speakLevel * 2;
        ctx.stroke();
        ctx.restore();
      }

      // — listening: circular oscilloscope on ring A, faded by its blend —
      if (b.listening > 0.02 && time.length > 0) {
        const BASE_R = RINGS[0][0];
        ctx.beginPath();
        for (let i = 0; i < time.length; i++) {
          const amp = (time[i] - 128) / 128;
          const a   = (i / time.length) * Math.PI * 2 - Math.PI / 2;
          const r   = BASE_R + amp * 20;
          const x   = cx + r * Math.cos(a);
          const y   = cy + r * Math.sin(a);
          i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        }
        ctx.closePath();
        ctx.strokeStyle = `rgba(255,180,0,${0.85 * b.listening})`;
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }

      // — core orb: pulse formulas mixed by the state blends —
      const idleW = Math.max(0, 1 - b.thinking - b.speaking);
      const pulse =
        idleW      * (1 + 0.06 * Math.sin(t * 0.018)) +
        b.thinking * (1 + 0.18 * Math.sin(t * 0.12)) +
        b.speaking * (1 + 0.04 * Math.sin(t * 0.04) + speakLevel * 0.35);

      const coreR  = 18 * pulse;
      const coreAlpha = 0.85 + 0.1 * b.speaking;
      const grad   = ctx.createRadialGradient(cx, cy, 0, cx, cy, coreR * 3);
      grad.addColorStop(0,    `rgba(235,250,255,${coreAlpha})`);
      grad.addColorStop(0.15, `rgba(160,235,255,${coreAlpha * 0.9})`);
      grad.addColorStop(0.35, "rgba(0,200,255,0.5)");
      grad.addColorStop(0.7,  "rgba(0,140,255,0.14)");
      grad.addColorStop(1,    "transparent");
      ctx.save();
      ctx.shadowColor = "rgba(0,210,255,0.8)";
      ctx.shadowBlur = 18;
      ctx.beginPath();
      ctx.arc(cx, cy, coreR * 3, 0, Math.PI * 2);
      ctx.fillStyle = grad;
      ctx.fill();
      ctx.restore();

      // — crosshair —
      const CH = 6;
      ctx.strokeStyle = "rgba(0,220,255,0.7)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(cx - CH, cy); ctx.lineTo(cx + CH, cy);
      ctx.moveTo(cx, cy - CH); ctx.lineTo(cx, cy + CH);
      ctx.stroke();

      ctx.restore();  // breathe scale

      rafRef.current = requestAnimationFrame(draw);
    }

    rafRef.current = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(rafRef.current);
    // Angles, blends, and audio buffers persist in refs across effect
    // restarts — no visual jump on state change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state, analyser, size]);

  return <canvas ref={canvasRef} className="block" />;
}
