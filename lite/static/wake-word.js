// Hands-free capture after the desktop shell reports "Hey Jarvis", plus a meter
// that shows the listener hears the room before and during a request.
const MIME_TYPES = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"];
const SPEECH_LEVEL = 0.02;   // RMS of float samples that counts as speaking
const END_SILENCE_MS = 1200; // stop after this much quiet once speech started
const NO_SPEECH_MS = 6000;   // give up if no request follows the wake word
const FOLLOW_UP_MS = 5000;   // how long to wait for a follow-up after a spoken answer
const SPEECH_FRAMES = 3;     // 300 ms of speech, so a door slam is not a request
const MAX_MS = 15000;
// Saying one of these to a follow-up ends the conversation instead of sending it.
const DONE = /^(?:no[,.]?\s*)?(?:thanks?(?: you)?|thank you|that'?s (?:all|it)|never ?mind|stop|nothing|no|you)(?:,? jarvis)?[.!]*$/i;
const NEAR_SCORE = 0.2;      // wake-word match that counts as "almost heard it"
const POLL_MS = 250;
const IDLE_POLL_MS = 2000;   // while the plugin is off

function meterWidth(level) {
  // Speech RMS sits around 0.02-0.2; a square-root curve keeps quiet rooms visible.
  return `${Math.round(Math.min(1, Math.sqrt(level * 8)) * 100)}%`;
}

export function installWakeWord({ indicator, meter, label, busy, onState, onText, onError }) {
  let active = false;
  let cancelled = false;
  let audio;

  function show(state, text, level) {
    indicator.hidden = false;
    indicator.dataset.state = state;
    if (label.textContent !== text) label.textContent = text;
    meter.style.width = meterWidth(level);
  }

  function chime(rising) {
    try {
      audio ??= new AudioContext();
      const start = audio.currentTime;
      for (const [offset, frequency] of (rising ? [[0, 660], [0.12, 880]] : [[0, 660], [0.12, 520]])) {
        const tone = audio.createOscillator();
        const gain = audio.createGain();
        tone.frequency.value = frequency;
        gain.gain.setValueAtTime(0.0001, start + offset);
        gain.gain.exponentialRampToValueAtTime(0.15, start + offset + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, start + offset + 0.11);
        tone.connect(gain).connect(audio.destination);
        tone.start(start + offset);
        tone.stop(start + offset + 0.12);
      }
    } catch {
      // A missing chime never blocks the request.
    }
  }

  async function poll() {
    let wait = IDLE_POLL_MS;
    if (!active && document.visibilityState === "visible") {
      try {
        const state = await fetch("/api/wake/level").then((reply) => reply.json());
        if (state.listening && !active) {
          const near = state.score >= NEAR_SCORE;
          show(near ? "near" : "idle", near ? "Hearing something like “Hey Jarvis”…"
            : "Listening for “Hey Jarvis”", state.level);
          wait = POLL_MS;
        } else if (!active) {
          indicator.hidden = true;
        }
      } catch {
        if (!active) indicator.hidden = true;
      }
    }
    setTimeout(poll, wait);
  }

  function resumeListening() {
    void fetch("/api/wake/resume", { method: "POST" }).catch(() => {});
  }

  function untilRequestEnds(analyser, followUp) {
    const samples = new Float32Array(analyser.fftSize);
    const started = performance.now();
    const text = followUp ? "Listening for a follow-up… (Esc to stop)" : "Listening for your request…";
    let speechFrames = 0;
    let quietSince = started;
    let floor = Infinity;
    return new Promise((resolve) => {
      const timer = setInterval(() => {
        analyser.getFloatTimeDomainData(samples);
        const level = Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length);
        const now = performance.now();
        show("request", text, level);
        // In a noisy room, speech has to stand out from the quietest level heard so far.
        floor = Math.min(floor, level);
        if (level >= Math.max(SPEECH_LEVEL, floor * 2)) {
          speechFrames += 1;
          quietSince = now;
        }
        const heard = speechFrames >= SPEECH_FRAMES;
        if (cancelled || (heard && now - quietSince >= END_SILENCE_MS)
            || (!heard && now - started >= (followUp ? FOLLOW_UP_MS : NO_SPEECH_MS)) || now - started >= MAX_MS) {
          clearInterval(timer);
          resolve(heard && !cancelled);
        }
      }, 100);
    });
  }

  // followUp: listen right after a spoken answer, without the wake word.
  async function capture(followUp = false) {
    if (active || busy()) {
      if (!followUp) resumeListening();
      return;
    }
    active = true;
    cancelled = false;
    let stream;
    let context;
    onError("");
    onState("recording");
    chime(true);
    show("request", followUp ? "Listening for a follow-up… (Esc to stop)"
      : "Heard “Hey Jarvis”. Listening for your request…", 0);
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      context = new AudioContext();
      const analyser = context.createAnalyser();
      analyser.fftSize = 2048;
      context.createMediaStreamSource(stream).connect(analyser);
      const mimeType = MIME_TYPES.find((type) => MediaRecorder.isTypeSupported(type));
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
      const chunks = [];
      recorder.addEventListener("dataavailable", (event) => {
        if (event.data.size) chunks.push(event.data);
      });
      const stopped = new Promise((resolve) => recorder.addEventListener("stop", resolve, { once: true }));
      recorder.start();
      const heard = await untilRequestEnds(analyser, followUp);
      recorder.stop();
      await stopped;
      chime(false);
      if (!heard) {
        // Silence after an answer just ends the conversation.
        if (!followUp && !cancelled) onError("Jarvis heard the wake word but no request after it.");
        return;
      }
      onState("transcribing");
      show("request", "Transcribing your request on this device…", 0);
      const audioBlob = new Blob(chunks, { type: recorder.mimeType || "application/octet-stream" });
      const reply = await fetch("/api/transcribe", { method: "POST", body: audioBlob });
      const data = await reply.json().catch(() => ({}));
      if (!reply.ok) throw new Error(data.detail || "Could not transcribe that request.");
      if (cancelled || (followUp && (!data.text || DONE.test(data.text.trim())))) return;
      if (data.text) onText(data.text);
      else onError("No speech was detected after the wake word.");
    } catch (error) {
      onError(error.name === "NotAllowedError"
        ? "Microphone access was denied. Allow microphone access in Windows settings."
        : error.message || "Could not record your request.");
    } finally {
      stream?.getTracks().forEach((track) => track.stop());
      void context?.close();
      active = false;
      onState("idle");
      resumeListening();
    }
  }

  window.addEventListener("jarvis-lite-wake", () => void capture());
  void poll();
  return {
    followUp: () => void capture(true),
    listening: () => active,
    // Esc: stop listening and send nothing.
    cancel: () => { if (active) cancelled = true; },
  };
}
