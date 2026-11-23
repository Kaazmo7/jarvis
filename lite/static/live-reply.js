// The reply as it streams in, with a playful "working on it" line until text arrives.
import { renderMarkdown } from "./markdown.js";

const WORDS = [
  "Ideating", "Computating", "Pondering", "Noodling", "Percolating", "Cogitating", "Ruminating",
  "Mulling it over", "Brewing", "Simmering", "Untangling", "Connecting dots", "Consulting the GPUs",
  "Herding tokens", "Warming up the neurons", "Doing the math", "Thinking very hard", "Marinating",
  "Scheming (nicely)", "Polishing words", "Rummaging", "Spelunking", "Hmm-ing", "Crunching",
];
const WORD_MS = 2400;

function shuffled() {
  const words = [...WORDS];
  for (let index = words.length - 1; index > 0; index -= 1) {
    const other = Math.floor(Math.random() * (index + 1));
    [words[index], words[other]] = [words[other], words[index]];
  }
  return words;
}

export function createLiveReply() {
  const item = document.createElement("article");
  item.className = "message live-reply";
  item.dataset.role = "assistant";
  item.setAttribute("aria-busy", "true");
  const body = document.createElement("div");
  body.className = "message-body";
  const name = document.createElement("span");
  name.className = "visually-hidden";
  name.textContent = "Jarvis is replying";
  const waiting = document.createElement("p");
  waiting.className = "thinking";
  const spinner = document.createElement("span");
  spinner.className = "thinking-spinner";
  spinner.setAttribute("aria-hidden", "true");
  spinner.textContent = "✻";
  const label = document.createElement("span");
  label.className = "thinking-label";
  label.setAttribute("aria-hidden", "true");
  waiting.append(spinner, label);
  const text = document.createElement("div");
  text.className = "markdown";
  text.hidden = true;
  body.append(name, text, waiting);
  item.append(body);

  const started = performance.now();
  const words = shuffled();
  let wordIndex = 0;
  let status = "";
  let reply = "";
  let frame = 0;

  function paintLabel() {
    const seconds = Math.floor((performance.now() - started) / 1000);
    const lead = status || `${words[wordIndex % words.length]}`;
    label.textContent = `${lead}…${seconds >= 3 ? ` ${seconds}s` : ""}`;
  }

  function paint() {
    frame = 0;
    text.innerHTML = renderMarkdown(reply);
    text.hidden = !reply;
    // Once text flows, the spinner only returns for a tool step or a final check.
    waiting.hidden = Boolean(reply) && !status;
  }

  paintLabel();
  const wordTimer = setInterval(() => { wordIndex += 1; }, WORD_MS);
  const clockTimer = setInterval(paintLabel, 250);

  return {
    element: item,
    add(piece) {
      reply += piece;
      status = "";
      frame ||= requestAnimationFrame(paint);
    },
    reset() {
      reply = "";
      frame ||= requestAnimationFrame(paint);
    },
    status(next) {
      status = next;
      paintLabel();
      frame ||= requestAnimationFrame(paint);
    },
    dispose() {
      clearInterval(wordTimer);
      clearInterval(clockTimer);
      if (frame) cancelAnimationFrame(frame);
    },
  };
}

// POST /api/chat/stream and hand each event to onEvent; resolves with the final "done" event.
export async function streamChat(body, onEvent) {
  const response = await fetch("/api/chat/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok || !response.headers.get("content-type")?.includes("ndjson")) {
    throw problem((await response.json().catch(() => null))?.detail);
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    buffer += value ?? "";
    const lines = buffer.split("\n");
    buffer = done ? "" : lines.pop();
    for (const line of lines) {
      if (!line.trim()) continue;
      const event = JSON.parse(line);
      if (event.type === "done") return event;
      if (event.type === "error") throw problem(event.detail);
      onEvent(event);
    }
    if (done) throw new Error("The reply stopped before it finished. Try sending again.");
  }
}

function problem(detail) {
  const message = typeof detail === "string" ? detail : detail?.message;
  const error = new Error(message ?? "Jarvis Lite could not complete the request.");
  error.code = detail?.code;
  return error;
}
