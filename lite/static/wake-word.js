// Hands-free capture after the desktop shell reports "Hey Jarvis".
const MIME_TYPES = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"];
const SPEECH_LEVEL = 0.02;   // RMS of float samples that counts as speaking
const END_SILENCE_MS = 1200; // stop after this much quiet once speech started
const NO_SPEECH_MS = 6000;   // give up if no request follows the wake word
const MAX_MS = 15000;

export function installWakeWord({ busy, onState, onText, onError }) {
  let active = false;

  function resumeListening() {
    void fetch("/api/wake/resume", { method: "POST" }).catch(() => {});
  }

  function untilRequestEnds(analyser) {
    const samples = new Float32Array(analyser.fftSize);
    const started = performance.now();
    let heard = false;
    let quietSince = started;
    let floor = Infinity;
    return new Promise((resolve) => {
      const timer = setInterval(() => {
        analyser.getFloatTimeDomainData(samples);
        const level = Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length);
        const now = performance.now();
        // In a noisy room, speech has to stand out from the quietest level heard so far.
        floor = Math.min(floor, level);
        if (level >= Math.max(SPEECH_LEVEL, floor * 2)) {
          heard = true;
          quietSince = now;
        }
        if ((heard && now - quietSince >= END_SILENCE_MS) || (!heard && now - started >= NO_SPEECH_MS)
            || now - started >= MAX_MS) {
          clearInterval(timer);
          resolve(heard);
        }
      }, 100);
    });
  }

  async function capture() {
    if (active || busy()) {
      resumeListening();
      return;
    }
    active = true;
    let stream;
    let context;
    onError("");
    onState("recording");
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
      const heard = await untilRequestEnds(analyser);
      recorder.stop();
      await stopped;
      if (!heard) {
        onError("Jarvis heard the wake word but no request after it.");
        return;
      }
      onState("transcribing");
      const audio = new Blob(chunks, { type: recorder.mimeType || "application/octet-stream" });
      const reply = await fetch("/api/transcribe", { method: "POST", body: audio });
      const data = await reply.json().catch(() => ({}));
      if (!reply.ok) throw new Error(data.detail || "Could not transcribe that request.");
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
}
