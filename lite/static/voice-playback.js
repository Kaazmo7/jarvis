export function installVoicePlayback(stopButton, onError) {
  let controller;
  let audio;
  let source;

  function stop() {
    controller?.abort();
    controller = undefined;
    audio?.pause();
    audio = undefined;
    if (source) URL.revokeObjectURL(source);
    source = undefined;
    stopButton.hidden = true;
  }

  async function speak(text) {
    stop();
    const call = new AbortController();
    controller = call;
    stopButton.hidden = false;
    try {
      const reply = await fetch("/api/voice/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: Array.from(text).slice(0, 4000).join("") }),
        signal: call.signal,
      });
      if (!reply.ok) throw new Error("Windows could not read the reply aloud.");
      const wav = await reply.blob();
      if (controller !== call) return;
      source = URL.createObjectURL(wav);
      audio = new Audio(source);
      audio.addEventListener("ended", () => { if (controller === call) stop(); }, { once: true });
      audio.addEventListener("error", () => {
        if (controller === call) {
          stop();
          onError("Windows could not play the reply.");
        }
      }, { once: true });
      await audio.play();
    } catch (error) {
      if (controller !== call) return;
      stop();
      onError(error.message);
    }
  }

  stopButton.addEventListener("click", stop);
  window.addEventListener("pagehide", stop);
  return { speak, stop };
}
