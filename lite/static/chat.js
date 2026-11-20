import { installMentions } from "./mentions.js";
import { installPlugins } from "./plugins.js";
import { installPushToTalk } from "./push-to-talk.js";
import { installSidebar } from "./sidebar.js";

const byId = (id) => document.getElementById(id);
const sidebar = byId("sidebar");
const menu = byId("menu-button");
const scrim = byId("scrim");
const newChat = byId("new-chat");
const recent = byId("history-list");
const historyEmpty = byId("history-empty");
const chatTitle = byId("chat-title");
const welcome = byId("welcome");
const transcript = byId("transcript");
const composer = byId("composer");
const input = byId("message");
const send = byId("send");
const microphone = byId("mic");
const notice = byId("notice");
const activity = byId("activity");
const chatPane = byId("chat-pane");
const views = {
  chat: { pane: byId("chat-pane"), tab: byId("chat-tab") },
  plugins: { pane: byId("plugins-pane"), tab: byId("plugins-tab"), title: "Plugins", heading: byId("plugins-heading") },
  settings: { pane: byId("settings-pane"), tab: byId("settings-tab"), title: "Settings", heading: byId("settings-heading") },
};
const keyForm = byId("nvidia-key-form");
const keyInput = byId("nvidia-key");
const saveKey = byId("save-nvidia-key");
const keyFeedback = byId("key-feedback");
const theme = byId("theme");
const enterPreference = byId("enter-to-send");
const voicePreference = byId("voice-preference");
const starterButtons = Array.from(document.querySelectorAll("[data-prompt]"));
const darkMode = matchMedia("(prefers-color-scheme: dark)");
const coarsePointer = matchMedia("(pointer: coarse)");
const mobile = matchMedia("(max-width: 760px)");
const dateFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });
const selectionKey = "jarvis-lite-conversation";
const preferencesKey = "jarvis-lite-preferences";
let preferences = loadPreferences();
let voiceAvailable = null;
let currentView = "chat";
let keySaving = false;
let keyStateVersion = 0;

let conversations = [];
let conversationId = null;
let messages = [];
let pendingMessage = "";
let loadingHistory = false;
let navigation = 0;
let voiceState = "idle";

function loadPreferences() {
  try {
    const saved = JSON.parse(localStorage.getItem(preferencesKey) ?? "{}");
    return {
      theme: ["system", "light", "dark"].includes(saved?.theme) ? saved.theme : "system",
      enterToSend: saved?.enterToSend !== false,
      microphone: saved?.microphone !== false,
    };
  } catch {
    return { theme: "system", enterToSend: true, microphone: true };
  }
}

function applyPreferences() {
  document.documentElement.dataset.theme = preferences.theme === "system"
    ? (darkMode.matches ? "dark" : "light")
    : preferences.theme;
  theme.value = preferences.theme;
  enterPreference.checked = preferences.enterToSend;
  voicePreference.checked = voiceAvailable === true && preferences.microphone;
  voicePreference.disabled = voiceAvailable !== true;
  microphone.hidden = voiceAvailable !== true || !preferences.microphone;
  byId("enter-hint").textContent = preferences.enterToSend
    ? "Enter to send · Shift + Enter for a new line"
    : "Use the send button to submit";
}

function savePreferences(changes) {
  preferences = { ...preferences, ...changes };
  try {
    localStorage.setItem(preferencesKey, JSON.stringify(preferences));
  } catch {
    // Preferences still apply for this visit when storage is unavailable.
  }
  applyPreferences();
}

theme.addEventListener("change", () => savePreferences({ theme: theme.value }));
enterPreference.addEventListener("change", () => savePreferences({ enterToSend: enterPreference.checked }));
voicePreference.addEventListener("change", () => savePreferences({ microphone: voicePreference.checked }));
darkMode.addEventListener("change", applyPreferences);
applyPreferences();

function inform(text) {
  notice.textContent = text;
  notice.hidden = !text;
}

function getSelection() {
  try {
    return localStorage.getItem(selectionKey);
  } catch {
    return null;
  }
}

function rememberSelection(value) {
  try {
    localStorage.setItem(selectionKey, value ?? "new");
  } catch {
    // History still lives on the server if browser storage is unavailable.
  }
}

async function request(path, options) {
  const response = await fetch(path, options);
  const body = await response.json().catch(() => null);
  if (!response.ok || body === null) {
    const detail = body?.detail;
    const message = typeof detail === "string" ? detail : detail?.message;
    const error = new Error(message ?? "Jarvis Lite could not complete the request.");
    error.code = detail?.code;
    throw error;
  }
  return body;
}

const sidebarController = installSidebar({ sidebar, button: menu, scrim, workspace: byId("main"), mobile });
const mentions = installMentions({
  input,
  request,
  loadPlugins: () => pluginsController.available(),
  onChange: updateControls,
  isLocked: () => locked() || loadingHistory,
});
const pluginsController = installPlugins({ request, insertIntoChat, previewNote });

function renderHeading() {
  chatTitle.textContent = views[currentView].title
    ?? conversations.find((item) => item.id === conversationId)?.title
    ?? "New chat";
}

function showView(view, focus = false) {
  if (view !== "chat" && voiceState !== "idle") cancelVoice();
  if (view !== "chat") mentions.dismiss();
  if (view !== "settings" && currentView === "settings") {
    keyInput.value = "";
    showKeyFeedback("");
    updateKeyControls();
  }
  currentView = view;
  for (const [name, panel] of Object.entries(views)) {
    const selected = name === view;
    panel.pane.hidden = !selected;
    if (selected) panel.tab.setAttribute("aria-current", "page");
    else panel.tab.removeAttribute("aria-current");
  }
  renderHeading();
  sidebarController.closeDrawer();
  if (view === "plugins") void pluginsController.show();
  if (focus && views[view].heading) views[view].heading.focus();
  if (focus && view === "chat" && !mobile.matches) input.focus();
}

function openChat() {
  if (location.hash === "#settings" || location.hash === "#plugins") history.replaceState(null, "", "#chat");
  showView("chat");
}

function previewNote(plugin, entry) {
  if (locked() || loadingHistory) return "Wait for the current chat to finish before attaching a note.";
  openChat();
  mentions.preview(plugin, entry);
  return null;
}

function insertIntoChat(text) {
  if (locked() || loadingHistory) return "Wait for the current chat to finish before inserting.";
  const draft = input.value.trimEnd();
  const joined = draft ? draft + "\n\n" + text : text;
  if (joined.length > input.maxLength) return "The draft is too long. Shorten it before inserting.";
  input.value = joined;
  openChat();
  updateControls();
  input.focus();
  input.setSelectionRange(input.value.length, input.value.length);
  return null;
}

function locked() {
  return Boolean(pendingMessage) || voiceState !== "idle";
}

function updateControls() {
  const busy = locked();
  newChat.disabled = busy;
  for (const button of recent.querySelectorAll("button")) button.disabled = busy;
  send.disabled = busy || loadingHistory || mentions.pending() || !input.value.trim();
  for (const button of starterButtons) button.disabled = busy || loadingHistory || Boolean(input.value.trim());
  input.readOnly = Boolean(pendingMessage) || loadingHistory;
  microphone.disabled = Boolean(pendingMessage) || loadingHistory || voiceState === "transcribing";
  let progress = "";
  if (pendingMessage) progress = "Waiting for NVIDIA…";
  else if (loadingHistory) progress = "Loading conversation…";
  else if (voiceState === "opening") progress = "Waiting for microphone access…";
  else if (voiceState === "recording") progress = "Recording. Press the microphone again to stop.";
  else if (voiceState === "transcribing") progress = "Transcribing on this device…";
  activity.textContent = progress;
  activity.hidden = !progress;
}

function renderHistory() {
  renderHeading();
  historyEmpty.hidden = conversations.length > 0;
  const rows = conversations.map((item) => {
    const row = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    if (item.id === conversationId) button.setAttribute("aria-current", "true");

    const label = document.createElement("span");
    label.textContent = item.title;
    const updated = document.createElement("small");
    updated.textContent = dateFormat.format(new Date(item.updated_at));
    button.append(label, updated);
    button.addEventListener("click", () => void selectConversation(item.id));
    row.append(button);
    return row;
  });
  recent.replaceChildren(...rows);
}

function copyAction(content) {
  const actions = document.createElement("div");
  actions.className = "message-actions";
  const button = document.createElement("button");
  button.className = "copy-button";
  button.type = "button";
  button.setAttribute("aria-label", "Copy reply");
  const icon = document.createElement("span");
  icon.className = "copy-icon";
  icon.setAttribute("aria-hidden", "true");
  const label = document.createElement("span");
  label.textContent = "Copy";
  button.append(icon, label);
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(content);
      label.textContent = "Copied";
      setTimeout(() => { label.textContent = "Copy"; }, 1500);
    } catch {
      inform("Could not copy the reply. You can still select the text.");
    }
  });
  actions.append(button);
  return actions;
}

function messageElement({ role, content }) {
  const item = document.createElement("article");
  item.className = "message";
  item.dataset.role = role;
  const body = document.createElement("div");
  body.className = "message-body";
  const name = document.createElement("span");
  name.className = "message-author";
  name.textContent = role === "user" ? "You" : "Jarvis";
  const text = document.createElement("p");
  text.className = "message-text";
  text.textContent = content;
  body.append(name, text);
  if (role === "assistant") {
    const avatar = document.createElement("span");
    avatar.className = "brand-mark message-avatar";
    avatar.setAttribute("aria-hidden", "true");
    avatar.append(document.createElement("span"));
    item.append(avatar);
    body.append(copyAction(content));
  }
  item.append(body);
  return item;
}

function renderMessages(forceEnd = false) {
  const scroll = transcript.parentElement;
  const nearEnd = scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop < 90;
  const shown = pendingMessage ? [...messages, { role: "user", content: pendingMessage }] : messages;
  transcript.replaceChildren(...shown.map(messageElement));
  chatPane.dataset.empty = String(!shown.length);
  welcome.hidden = shown.length > 0;
  transcript.hidden = shown.length === 0;
  if (shown.length && (nearEnd || forceEnd)) {
    requestAnimationFrame(() => { scroll.scrollTop = scroll.scrollHeight; });
  }
}

async function selectConversation(id, focus = true) {
  if (locked()) return;
  const currentRequest = ++navigation;
  loadingHistory = true;
  inform("");
  updateControls();
  try {
    const result = await request("/api/conversations/" + encodeURIComponent(id));
    if (currentRequest !== navigation) return;
    if (conversationId !== result.conversation.id) {
      mentions.dismiss();
      mentions.clear();
    }
    conversationId = result.conversation.id;
    messages = result.messages;
    rememberSelection(conversationId);
    renderHistory();
    renderMessages(true);
    if (focus) openChat();
    if (focus && !mobile.matches) input.focus();
  } catch (error) {
    if (currentRequest === navigation) inform(error.message);
  } finally {
    if (currentRequest === navigation) {
      loadingHistory = false;
      updateControls();
    }
  }
}

newChat.addEventListener("click", () => {
  if (locked()) return;
  navigation += 1;
  loadingHistory = false;
  conversationId = null;
  messages = [];
  input.value = "";
  mentions.dismiss();
  mentions.clear();
  rememberSelection(null);
  inform("");
  renderHistory();
  renderMessages();
  openChat();
  updateControls();
  input.focus();
});

for (const button of starterButtons) {
  button.addEventListener("click", () => {
    if (button.disabled) return;
    input.value = button.dataset.prompt;
    input.focus();
    const start = input.value.indexOf("[");
    const end = input.value.indexOf("]", start);
    if (start !== -1 && end !== -1) input.setSelectionRange(start, end + 1);
    updateControls();
  });
}

input.addEventListener("input", () => {
  void mentions.showPicker();
  updateControls();
});
input.addEventListener("keydown", (event) => {
  if (mentions.handleKeydown(event)) return;
  if (event.key !== "Enter" || event.shiftKey || event.isComposing || event.keyCode === 229) return;
  if (!preferences.enterToSend || mobile.matches || coarsePointer.matches) return;
  event.preventDefault();
  if (!send.disabled) composer.requestSubmit();
});

composer.addEventListener("submit", async (event) => {
  event.preventDefault();
  const content = input.value.trim();
  if (locked() || loadingHistory || mentions.pending() || !content) return;
  const attached = mentions.context();
  navigation += 1;
  pendingMessage = content;
  input.value = "";
  inform("");
  renderMessages();
  updateControls();
  try {
    const result = await request("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        conversation_id: conversationId,
        message: content,
        ...(attached ? { context: attached } : {}),
      }),
    });
    conversationId = result.conversation.id;
    rememberSelection(conversationId);
    conversations = [result.conversation, ...conversations.filter((item) => item.id !== conversationId)];
    messages = result.messages;
    mentions.clear();
    renderHistory();
    if (result.activity?.length) inform(`Jarvis checked ${result.activity.join(" and ")} for this reply.`);
    const proposal = result.proposals?.at(-1);
    if (proposal) {
      const done = { send_mail: "Email sent.", create_event: "Event created.", edit_event: "Event updated." };
      if (!pluginsController.review(proposal, (action) => inform(done[action] ?? "Done."))) {
        inform("Jarvis prepared a draft, but it could not be shown for review. Ask again.");
      }
    }
  } catch (error) {
    input.value = content;
    if (error.code === "note_stale" || error.code === "context_stale") mentions.clear();
    inform(error.message);
  } finally {
    pendingMessage = "";
    renderMessages();
    updateControls();
    input.focus();
  }
});

const cancelVoice = installPushToTalk(microphone, {
  onState: (state) => { voiceState = state; updateControls(); },
  onError: inform,
  onText: (text) => {
    const space = input.value && !/\s$/.test(input.value) ? " " : "";
    input.value = (input.value + space + text).slice(0, input.maxLength);
    updateControls();
    input.focus();
  },
});

function hashView() {
  const route = location.hash.slice(1);
  return ["chat", "plugins", "settings"].includes(route) ? route : "chat";
}

window.addEventListener("hashchange", () => {
  if (location.hash !== "#main") showView(hashView(), true);
});
for (const [name, { tab }] of Object.entries(views)) {
  tab.addEventListener("click", () => {
    if (location.hash === tab.hash) showView(name, true);
  });
}
showView(hashView());

function renderKeyStatus({ configured, key_source: source }) {
  const state = configured ? "configured" : "missing";
  byId("provider-dot").dataset.state = state;
  byId("provider-status").textContent = configured ? "Key configured" : "Setup required";
  byId("key-state").dataset.state = state;
  byId("key-state").textContent = configured ? "Configured" : "Required";
  byId("nvidia-key-help").hidden = configured;
  const description = byId("key-description");
  if (source === "settings") {
    description.textContent = "Saved in your device’s credential store. Enter a new key to replace it.";
  } else if (configured) {
    description.textContent = "Using the server’s startup configuration. A key saved here takes priority.";
  } else {
    description.textContent = "Paste your key to send messages through NVIDIA.";
  }
}

function showKeyFeedback(message, error = false) {
  keyFeedback.textContent = message;
  keyFeedback.dataset.error = String(error);
  keyFeedback.hidden = !message;
}

function updateKeyControls() {
  keyInput.readOnly = keySaving;
  saveKey.disabled = keySaving || !keyInput.value.trim();
  saveKey.textContent = keySaving ? "Saving…" : "Save key";
}

keyInput.addEventListener("input", () => {
  showKeyFeedback("");
  updateKeyControls();
});
keyForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const secret = keyInput.value.trim();
  if (keySaving || !secret) return;
  keySaving = true;
  showKeyFeedback("");
  updateKeyControls();

  try {
    const result = await request("/api/settings/nvidia-key", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key: secret }),
    });
    keyStateVersion += 1;
    renderKeyStatus(result);
    keyInput.value = "";
    if (currentView === "settings") showKeyFeedback("Key saved. Lite will use it for your next message.");
  } catch (error) {
    if (currentView === "settings") showKeyFeedback(error.message, true);
  } finally {
    keySaving = false;
    updateKeyControls();
  }
});

async function loadStatus() {
  const version = keyStateVersion;
  try {
    const status = await request("/api/status");
    if (version === keyStateVersion) renderKeyStatus(status);
    byId("model-value").textContent = status.model;
    let voiceDescription = "Enable JARVIS_LITE_VOICE and install Faster Whisper to use the microphone.";
    if (status.desktop) voiceDescription = "Push-to-talk is unavailable in this desktop build.";
    if (status.voice) voiceDescription = "Show the microphone in the composer.";
    byId("voice-description").textContent = voiceDescription;
    voiceAvailable = status.voice;
    applyPreferences();
  } catch (error) {
    if (version === keyStateVersion) {
      byId("provider-status").textContent = "Unavailable";
      byId("key-state").textContent = "Unavailable";
      byId("key-description").textContent = "Could not load NVIDIA setup status.";
    }
    byId("model-value").textContent = "Unavailable";
    byId("voice-description").textContent = "Could not load microphone status.";
    if (notice.hidden) inform(error.message);
  }
}

async function loadHistory() {
  const currentRequest = navigation;
  try {
    const { conversations: saved } = await request("/api/conversations");
    if (currentRequest !== navigation) {
      const ids = new Set(conversations.map((item) => item.id));
      conversations.push(...saved.filter((item) => !ids.has(item.id)));
      renderHistory();
      updateControls();
      return;
    }
    conversations = saved;
    renderHistory();
    updateControls();
    const selected = getSelection();
    const restore = saved.find((item) => item.id === selected) ?? saved[0];
    if (selected !== "new" && restore) await selectConversation(restore.id, false);
  } catch (error) {
    if (notice.hidden) inform(error.message);
  }
}

void loadStatus();
void loadHistory();
