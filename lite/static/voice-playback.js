// Turn a Markdown reply into text a voice can read: no symbols, links or citation numbers.
export function speakable(markdown) {
  return markdown
    .replace(/```[\s\S]*?```/g, " (code example on screen) ")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/!?\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/\[\d+\]/g, "")
    .replace(/^\s{0,3}#{1,6}\s+/gm, "")
    .replace(/^\s*(?:[-*+]|\d+[.)])\s+/gm, "")
    .replace(/^\s*>\s?/gm, "")
    .replace(/^\s*\|?(?:\s*:?-{3,}:?\s*\|?)+\s*$/gm, "")
    .replace(/(\*\*|\*|~~)(?=\S)([^\n]*?\S)\1/g, "$2")
    .replace(/https?:\/\/\S+/g, "a link")
    .split("\n")
    // Table cells become a comma list; each line ends as a sentence so the voice pauses.
    .map((line) => line.replace(/^\s*\|/, "").replace(/\|\s*$/, "").replace(/\s*\|\s*/g, ", ").trim())
    .filter(Boolean)
    .map((line) => (/[.!?:;,)]$/.test(line) ? line : `${line}.`))
    .join(" ")
    .replace(/\s+/g, " ")
    .trim();
}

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

  // onEnd runs only when the reply plays to the end, not when it is stopped.
  async function speak(text, onEnd) {
    stop();
    const call = new AbortController();
    controller = call;
    stopButton.hidden = false;
    try {
      const reply = await fetch("/api/voice/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: Array.from(speakable(text)).slice(0, 4000).join("") }),
        signal: call.signal,
      });
      if (!reply.ok) throw new Error("Windows could not read the reply aloud.");
      const wav = await reply.blob();
      if (controller !== call) return;
      source = URL.createObjectURL(wav);
      audio = new Audio(source);
      audio.addEventListener("ended", () => {
        if (controller !== call) return;
        stop();
        onEnd?.();
      }, { once: true });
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
  return { speak, stop, speaking: () => Boolean(controller) };
}
