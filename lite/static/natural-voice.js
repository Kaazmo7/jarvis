// Settings > Preferences: the Kokoro voice, downloaded on first use.
const megabytes = (bytes) => Math.round(bytes / 1_000_000);

export function installNaturalVoice({ request }) {
  const status = document.getElementById("natural-voice-status");
  const button = document.getElementById("natural-voice-download");
  let timer = 0;

  function render(pack) {
    const size = `${megabytes(pack.total)} MB`;
    button.hidden = !["missing", "failed"].includes(pack.state);
    button.textContent = pack.state === "failed" ? "Try again" : "Download";
    if (pack.state === "ready") {
      status.textContent = "Ready. Spoken replies use the Kokoro voice.";
    } else if (pack.state === "downloading") {
      const percent = pack.total ? Math.floor((pack.done / pack.total) * 100) : 0;
      status.textContent = `Downloading… ${percent}% (${megabytes(pack.done)} of ${size}). `
        + "Spoken replies use the Windows voice until it finishes.";
    } else if (pack.state === "failed") {
      status.textContent = `The download didn't finish. ${pack.error}`;
    } else {
      status.textContent = `Not downloaded (${size}). It downloads when you turn on Hey Jarvis or Voice; `
        + "until then spoken replies use the Windows voice.";
    }
  }

  async function refresh() {
    clearTimeout(timer);
    try {
      const pack = await request("/api/voice/pack");
      render(pack);
      if (pack.state === "downloading") timer = setTimeout(refresh, 1500);
    } catch {
      status.textContent = "Could not check the voice download.";
    }
  }

  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      render(await request("/api/voice/pack", { method: "POST" }));
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
      void refresh();
    }
  });
  void refresh();
  return { refresh };
}
