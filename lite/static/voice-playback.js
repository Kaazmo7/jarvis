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

// Where a streaming reply can be cut so the voice can start: after the first sentence,
// then in chunks of at least `min` characters, never inside an unfinished code block.
export function speechCut(text, min) {
  for (const match of text.matchAll(/[.!?]["')\]]*(?=\s)|\n/g)) {
    const end = match.index + match[0].length;
    // An odd number of fences before the cut means it falls inside a code block.
    if (end >= min && (text.slice(0, end).split("```").length - 1) % 2 === 0) return end;
  }
  return -1;
}

export function installVoicePlayback(stopButton, onError) {
  let controller;
  let audio;
  let source;
  let wakeLoop;

  function stop() {
    controller?.abort();
    controller = undefined;
    wakeLoop?.();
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

  // Speak a reply while it is still arriving: add() streamed text, then finish().
  // onEnd runs only if every part plays to the end.
  function speakStream(onEnd) {
    stop();
    const call = new AbortController();
    controller = call;
    stopButton.hidden = false;
    const clips = [];
    let finished = false;
    let pending = "";

    async function synthesize(text) {
      const reply = await fetch("/api/voice/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: Array.from(text).slice(0, 4000).join("") }),
        signal: call.signal,
      });
      if (!reply.ok) throw new Error("Windows could not read the reply aloud.");
      return URL.createObjectURL(await reply.blob());
    }

    function queue(text) {
      const spoken = speakable(text);
      if (!spoken || controller !== call) return;
      const clip = synthesize(spoken);
      clip.catch(() => {});
      clips.push(clip);
      wakeLoop?.();
    }

    async function play() {
      for (let index = 0; ; index += 1) {
        while (index >= clips.length && !finished && controller === call) {
          await new Promise((resolve) => { wakeLoop = resolve; });
        }
        if (controller !== call) return;
        if (index >= clips.length) break;
        const url = await clips[index];
        if (controller !== call) {
          URL.revokeObjectURL(url);
          return;
        }
        source = url;
        audio = new Audio(url);
        const played = new Promise((resolve, reject) => {
          // "pause" also fires when stop() cuts it off.
          audio.addEventListener("ended", resolve, { once: true });
          audio.addEventListener("pause", resolve, { once: true });
          audio.addEventListener("error", () => reject(new Error("Windows could not play the reply.")), { once: true });
        });
        await audio.play();
        await played;
        URL.revokeObjectURL(url);
        if (source === url) source = undefined;
      }
      stop();
      onEnd?.();
    }

    play().catch((error) => {
      if (controller !== call) return;
      stop();
      onError(error.message);
    });
    return {
      add(text) {
        pending += text;
        let cut;
        while ((cut = speechCut(pending, clips.length ? 160 : 1)) > 0) {
          queue(pending.slice(0, cut));
          pending = pending.slice(cut);
        }
      },
      finish() {
        queue(pending);
        pending = "";
        finished = true;
        wakeLoop?.();
      },
    };
  }

  stopButton.addEventListener("click", stop);
  window.addEventListener("pagehide", stop);
  return { speak, speakStream, stop, speaking: () => Boolean(controller) };
}
