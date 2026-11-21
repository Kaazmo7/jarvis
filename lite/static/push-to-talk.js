const MIME_TYPES = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"];
const MAX_RECORDING_MS = 45_000;

export function installPushToTalk(button, { onState, onText, onError }) {
  let state = "idle";
  let recorder;
  let stream;
  let timer;
  let attempt = 0;

  function changeState(value) {
    state = value;
    const recording = value === "recording";
    const label = recording ? "Stop push-to-talk" : "Start push-to-talk";
    button.setAttribute("aria-pressed", String(recording));
    button.setAttribute("aria-label", label);
    button.title = label;
    onState(value);
  }

  function releaseStream() {
    clearTimeout(timer);
    stream?.getTracks().forEach((track) => track.stop());
    stream = undefined;
  }

  async function finish(chunks, mimeType, currentAttempt) {
    if (currentAttempt !== attempt) return;
    releaseStream();
    recorder = undefined;
    const audio = new Blob(chunks, { type: mimeType || chunks[0]?.type || "application/octet-stream" });
    if (!audio.size) {
      changeState("idle");
      onError("No audio was recorded. Try again.");
      return;
    }
    changeState("transcribing");
    try {
      const reply = await fetch("/api/transcribe", { method: "POST", body: audio });
      const data = await reply.json().catch(() => ({}));
      if (!reply.ok) throw new Error(data.detail || "Could not transcribe that recording.");
      if (currentAttempt !== attempt) return;
      if (data.text) onText(data.text);
      else onError("No speech was detected. Try speaking closer to the microphone.");
    } catch (error) {
      if (currentAttempt === attempt) onError(error.message);
    } finally {
      if (currentAttempt === attempt) changeState("idle");
    }
  }

  function stop() {
    if (recorder?.state === "recording") recorder.stop();
  }

  button.addEventListener("click", async () => {
    if (state === "recording") {
      stop();
      return;
    }
    if (state !== "idle") return;
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      onError("This browser cannot record audio here. You can still type a message.");
      return;
    }

    const currentAttempt = ++attempt;
    onError("");
    changeState("opening");
    try {
      const acquired = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (currentAttempt !== attempt) {
        acquired.getTracks().forEach((track) => track.stop());
        return;
      }
      stream = acquired;
      const mimeType = MIME_TYPES.find((type) => MediaRecorder.isTypeSupported(type));
      recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
      const actualMimeType = recorder.mimeType;
      const chunks = [];
      recorder.addEventListener("dataavailable", (event) => {
        if (event.data.size) chunks.push(event.data);
      });
      recorder.addEventListener("stop", () => void finish(chunks, actualMimeType, currentAttempt), { once: true });
      recorder.addEventListener("error", () => {
        if (currentAttempt !== attempt) return;
        attempt += 1;
        releaseStream();
        recorder = undefined;
        changeState("idle");
        onError("The microphone stopped unexpectedly. Try again.");
      }, { once: true });
      recorder.start();
      changeState("recording");
      timer = setTimeout(stop, MAX_RECORDING_MS);
    } catch (error) {
      if (currentAttempt !== attempt) return;
      releaseStream();
      recorder = undefined;
      changeState("idle");
      onError(error.name === "NotAllowedError"
        ? "Microphone access was denied. Allow microphone access in your system or browser settings."
        : "Could not open the microphone. Check that a microphone is connected.");
    }
  });

  function cancelCapture() {
    attempt += 1;
    stop();
    releaseStream();
    recorder = undefined;
    changeState("idle");
  }

  window.addEventListener("pagehide", cancelCapture);
  return cancelCapture;
}
