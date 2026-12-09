import { renderMarkdown } from "./markdown.js";
import { installMentions } from "./mentions.js";
import { installFiles } from "./files.js";
import { installQuickTemplates } from "./quick-templates.js";
import { installModelPicker } from "./model-picker.js";
import { installPlugins } from "./plugins.js";
import { installPushToTalk } from "./push-to-talk.js";
import { installWakeWord } from "./wake-word.js";
import { installVoicePlayback } from "./voice-playback.js";
import { appLaunchRequest, installComputerUse } from "./computer-use.js";
import { installSidebar } from "./sidebar.js";
import { installChatList } from "./chat-list.js";
import { createLiveReply, streamChat } from "./live-reply.js";
import { installNaturalVoice } from "./natural-voice.js";

const byId = (id) => document.getElementById(id);
const sidebar = byId("sidebar");
const menu = byId("menu-button");
const scrim = byId("scrim");
const newChat = byId("new-chat");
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
};
const settingsDialog = byId("settings-pane");
const settingsSections = settingsDialog.querySelectorAll(".settings-nav button");
let settingsOpener = null;
const keyForm = byId("nvidia-key-form");
const keyInput = byId("nvidia-key");
const saveKey = byId("save-nvidia-key");
const keyFeedback = byId("key-feedback");
const theme = byId("theme");
const enterPreference = byId("enter-to-send");
const voicePreference = byId("voice-preference");
const speakPreference = byId("speak-replies");
const starterButtons = Array.from(document.querySelectorAll("[data-prompt]"));
const darkMode = matchMedia("(prefers-color-scheme: dark)");
const coarsePointer = matchMedia("(pointer: coarse)");
const mobile = matchMedia("(max-width: 760px)");
const dateFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });
const selectionKey = "jarvis-lite-conversation";
const preferencesKey = "jarvis-lite-preferences";
let preferences = loadPreferences();
let voiceAvailable = null;
let voicePlaybackAvailable = false;
let dictatedDraft = false;
// Set for the one message sent hands-free after "Hey Jarvis"; its reply is read aloud.
let wakeRequest = false;
let currentView = "chat";
let keySaving = false;
let keyStateVersion = 0;

let conversations = [];
let conversationId = null;
let openedConversation = null;
let messages = [];
let pendingMessage = "";
let liveReply = null;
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
      speakReplies: saved?.speakReplies === true,
    };
  } catch {
    return { theme: "system", enterToSend: true, microphone: true, speakReplies: false };
  }
}

function applyPreferences() {
  document.documentElement.dataset.theme = preferences.theme === "system"
    ? (darkMode.matches ? "dark" : "light")
    : preferences.theme;
  theme.querySelector(`input[value="${preferences.theme}"]`).checked = true;
  enterPreference.checked = preferences.enterToSend;
  voicePreference.checked = voiceAvailable === true && preferences.microphone;
  voicePreference.disabled = voiceAvailable !== true;
  microphone.hidden = voiceAvailable !== true || !preferences.microphone;
  speakPreference.disabled = !voicePlaybackAvailable;
  speakPreference.checked = voicePlaybackAvailable && preferences.speakReplies;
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

theme.addEventListener("change", (event) => savePreferences({ theme: event.target.value }));
enterPreference.addEventListener("change", () => savePreferences({ enterToSend: enterPreference.checked }));
voicePreference.addEventListener("change", () => savePreferences({ microphone: voicePreference.checked }));
speakPreference.addEventListener("change", () => savePreferences({ speakReplies: speakPreference.checked }));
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
const chatList = installChatList({
  request,
  dateFormat,
  inform,
  getConversations: () => conversations,
  setConversations(updated) {
    conversations = updated;
    renderHistory();
  },
  onOpen: (id) => void selectConversation(id),
  onDeleted(id) {
    if (id === conversationId) startNewChat();
  },
  onRender() {
    sidebarController.filterHistory();
    updateControls();
  },
});
const files = installFiles({
  onChange: (added) => mentions.folderChanged(added),
  onFile: (entry) => void files.read(entry).then(mentions.previewFile, (error) => inform(error.message)),
});
const mentions = installMentions({
  input,
  request,
  files,
  loadPlugins: () => pluginsController.available(),
  onChange: updateControls,
  isLocked: () => locked() || loadingHistory,
});
let shownComputerTask = "";
const computer = installComputerUse({
  request, input,
  onChange: () => {
    const task = computer.pendingText();
    if (task !== shownComputerTask) {
      shownComputerTask = task;
      renderMessages();
    }
    updateControls();
  },
  onStarted: () => {
    input.value = "";
    dictatedDraft = false;
    mentions.clear();
    inform("");
  },
  onComplete: (id) => {
    rememberSelection(id);
    loadingHistory = true;
    updateControls();
    void loadHistory().finally(() => {
      loadingHistory = false;
      updateControls();
    });
  },
});
const pluginsController = installPlugins({
  request, insertIntoChat, previewNote, onVoiceChanged: refreshVoice, onComputerChanged: computer.refresh,
  onSpeechChanged: () => void naturalVoice.refresh(),
});
installQuickTemplates({ request, input, insertIntoChat, inform });
const modelPicker = installModelPicker({ request });

function renderHeading() {
  chatTitle.textContent = views[currentView].title
    ?? conversations.find((item) => item.id === conversationId)?.title
    ?? (openedConversation?.id === conversationId ? openedConversation?.title : undefined)
    ?? "New chat";
}

function showView(view, focus = false) {
  if (view !== "chat" && voiceState !== "idle") cancelVoice();
  if (view !== "chat") voicePlayback.stop();
  if (view !== "chat") mentions.dismiss();
  sidebarController.closeDrawer();
  if (view === "settings") {
    if (!settingsDialog.open) settingsDialog.showModal();
    return;
  }
  if (settingsDialog.open) settingsDialog.close();
  currentView = view;
  for (const [name, panel] of Object.entries(views)) {
    const selected = name === view;
    panel.pane.hidden = !selected;
    if (selected) panel.tab.setAttribute("aria-current", "page");
    else panel.tab.removeAttribute("aria-current");
  }
  renderHeading();
  if (view === "plugins") void pluginsController.show();
  if (focus && views[view].heading) views[view].heading.focus();
  if (focus && view === "chat" && !mobile.matches) input.focus();
}

function openChat() {
  if (location.hash === "#settings" || location.hash === "#plugins") history.replaceState(null, "", "#chat");
  showView("chat");
}

function previewNote(plugin, entry) {
  if (locked() || loadingHistory || computer.reviewing()) return "Finish the current task review or chat before attaching a note.";
  openChat();
  mentions.preview(plugin, entry);
  return null;
}

function insertIntoChat(text) {
  if (locked() || loadingHistory || computer.reviewing()) return "Finish the current task review or chat before inserting.";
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
  return Boolean(pendingMessage) || voiceState !== "idle" || computer.active();
}

function updateControls() {
  const busy = locked();
  newChat.disabled = busy;
  byId("attach-context").disabled = busy || loadingHistory || computer.reviewing();
  byId("browse-folder").disabled = busy || loadingHistory || computer.reviewing();
  for (const button of sidebar.querySelectorAll(".history button")) button.disabled = busy;
  send.disabled = busy || loadingHistory || mentions.pending() || computer.reviewing() || !input.value.trim();
  const sendLabel = computer.selected() || (!mentions.context() && appLaunchRequest(input.value)) ? "Review computer task" : "Send";
  send.setAttribute("aria-label", sendLabel);
  send.title = sendLabel;
  for (const button of starterButtons) button.disabled = busy || loadingHistory || Boolean(input.value.trim());
  input.readOnly = Boolean(pendingMessage) || loadingHistory || computer.active() || computer.reviewing();
  microphone.disabled = Boolean(pendingMessage) || loadingHistory || computer.active() || computer.reviewing() || voiceState === "transcribing";
  let progress = "";
  // A pending reply shows its own progress in the transcript.
  if (loadingHistory) progress = "Loading conversation…";
  else if (voiceState === "opening") progress = "Waiting for microphone access…";
  else if (voiceState === "recording") progress = "Recording. Press the microphone again to stop.";
  else if (voiceState === "transcribing") progress = "Transcribing on this device…";
  activity.textContent = progress;
  activity.hidden = !progress;
}

function renderHistory() {
  renderHeading();
  chatList.render(conversationId);
}

function copyAction(content) {
  const actions = document.createElement("div");
  actions.className = "message-actions";
  const button = document.createElement("button");
  button.className = "copy-button icon-button";
  button.type = "button";
  button.setAttribute("aria-label", "Copy reply");
  button.title = "Copy reply";
  const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  icon.classList.add("icon");
  icon.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", "/assets/icons.svg#copy");
  icon.append(use);
  const label = document.createElement("span");
  label.setAttribute("role", "status");
  button.append(icon, label);
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(content);
      label.textContent = "Copied";
      setTimeout(() => { label.textContent = ""; }, 1500);
    } catch {
      inform("Could not copy the reply. You can still select the text.");
    }
  });
  const mark = document.createElement("img");
  mark.src = "/assets/spark.svg";
  mark.alt = "";
  mark.className = "response-mark";
  actions.append(mark, button);
  return actions;
}

function messageElement({ role, content, sources }) {
  const item = document.createElement("article");
  item.className = "message";
  item.dataset.role = role;
  const body = document.createElement("div");
  body.className = "message-body";
  const name = document.createElement("span");
  name.className = "visually-hidden";
  name.textContent = role === "user" ? "You" : "Jarvis";
  const text = document.createElement(role === "assistant" ? "div" : "p");
  if (role === "assistant") {
    text.className = "markdown";
    text.innerHTML = renderMarkdown(content);
  } else {
    text.className = "message-text";
    text.textContent = content;
  }
  body.append(name, text);
  if (role === "assistant") {
    if (sources?.length) {
      const details = document.createElement("details");
      details.className = "message-sources";
      const summary = document.createElement("summary");
      summary.textContent = "Sources opened";
      const list = document.createElement("ol");
      for (const source of sources) {
        const entry = document.createElement("li");
        entry.value = source.source_id;
        const url = URL.canParse(source.url) ? new URL(source.url) : null;
        if (url?.protocol !== "https:" || url.username || url.password) continue;
        const link = document.createElement("a");
        link.href = url.href;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = source.title;
        entry.append(link);
        list.append(entry);
      }
      details.append(summary, list);
      body.append(details);
    }
    body.append(copyAction(content));
  }
  item.append(body);
  return item;
}

function renderMessages(forceEnd = false) {
  const scroll = transcript.parentElement;
  const nearEnd = scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop < 90;
  const pending = pendingMessage || shownComputerTask;
  const shown = pending ? [...messages, { role: "user", content: pending }] : messages;
  const elements = shown.map(messageElement);
  if (pendingMessage && liveReply) elements.push(liveReply.element);
  transcript.replaceChildren(...elements);
  chatPane.dataset.empty = String(!shown.length);
  input.placeholder = shown.length ? "Reply to Jarvis…" : "How can I help you today?";
  welcome.hidden = shown.length > 0;
  transcript.hidden = shown.length === 0;
  if (shown.length && (nearEnd || forceEnd)) {
    requestAnimationFrame(() => { scroll.scrollTop = scroll.scrollHeight; });
  }
}

// Keep a streaming reply in view unless the reader has scrolled up.
function followReply() {
  const scroll = transcript.parentElement;
  if (scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop < 160) {
    requestAnimationFrame(() => { scroll.scrollTop = scroll.scrollHeight; });
  }
}

async function selectConversation(id, focus = true) {
  if (locked()) return;
  if (focus) computer.resetReview();
  voicePlayback.stop();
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
    openedConversation = result.conversation;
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

newChat.addEventListener("click", () => startNewChat());

function startNewChat() {
  if (locked()) return;
  computer.resetReview();
  voicePlayback.stop();
  dictatedDraft = false;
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
}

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
  if (!input.value.trim()) dictatedDraft = false;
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
  const spokenRequest = wakeRequest;
  wakeRequest = false;
  const content = input.value.trim();
  if (locked() || loadingHistory || mentions.pending() || computer.reviewing() || !content) return;
  const attached = mentions.context();
  const launch = !attached && appLaunchRequest(content);
  if (launch) {
    if (!computer.available()) return inform("Enable Computer Use in Plugins on Windows, then try again.");
    computer.prepare({ task: content, conversation_id: conversationId, launch_app: launch[0] }, launch[1]);
    return;
  }
  if (computer.selected()) {
    if (content.length > 2500) return inform("Keep computer tasks to 2,500 characters.");
    if (attached?.context) return inform("Choose a file attachment or remove the plugin attachment before starting.");
    computer.prepare({ task: content, conversation_id: conversationId, ...(attached ?? {}) });
    return;
  }
  voicePlayback.stop();
  navigation += 1;
  pendingMessage = content;
  liveReply = createLiveReply();
  input.value = "";
  inform("");
  renderMessages(true);
  updateControls();
  const readAloud = (spokenRequest || (dictatedDraft && voicePlaybackAvailable && preferences.speakReplies))
    && currentView === "chat" && !settingsDialog.open;
  // After a hands-free answer, keep listening briefly so a follow-up needs no "Hey Jarvis".
  const afterSpeech = spokenRequest ? wake.followUp : undefined;
  let speech = null;
  try {
    const result = await streamChat({ conversation_id: conversationId, message: content, ...attached }, (event) => {
      if (event.type === "delta") {
        liveReply.add(event.text);
        followReply();
        // Start reading aloud after the first sentence instead of waiting for the whole reply.
        if (readAloud) {
          speech ??= voicePlayback.speakStream(afterSpeech);
          speech.add(event.text);
        }
      } else if (event.type === "reset") {
        liveReply.reset();
        if (speech) voicePlayback.stop();
        speech = null;
      } else if (event.type === "status") {
        liveReply.status(event.text);
      }
    });
    if (result.computer_proposal) {
      if (spokenRequest) void voicePlayback.speak("I need your approval on screen before I start that task.");
      input.value = content;
      computer.prepare({ task: content, conversation_id: conversationId,
        deliverable: result.computer_proposal.deliverable, ...(attached ?? {}) },
        null, result.computer_proposal.purpose);
      return;
    }
    conversationId = result.conversation.id;
    rememberSelection(conversationId);
    conversations = [result.conversation, ...conversations.filter((item) => item.id !== conversationId)];
    messages = result.messages;
    const reply = messages.at(-1);
    if (speech) speech.finish();
    else if (readAloud && reply?.role === "assistant") void voicePlayback.speak(reply.content, afterSpeech);
    dictatedDraft = false;
    mentions.clear();
    renderHistory();
    if (result.activity?.length) inform(`Jarvis checked ${result.activity.join(" and ")} for this reply.`);
    if (result.fallback) {
      inform(`${result.fallback.from} didn't answer, so ${result.fallback.to} answered instead. `
        + "If this keeps happening, choose another model below.");
    }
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
    if (spokenRequest) void voicePlayback.speak(error.message);
  } finally {
    pendingMessage = "";
    liveReply.dispose();
    liveReply = null;
    renderMessages();
    updateControls();
    if (!computer.reviewing()) input.focus();
  }
});

const voicePlayback = installVoicePlayback(byId("stop-speaking"), inform);
const cancelVoice = installPushToTalk(microphone, {
  onState: (state) => {
    if (state === "opening") voicePlayback.stop();
    voiceState = state;
    updateControls();
  },
  onError: inform,
  onText: (text) => {
    dictatedDraft = true;
    const space = input.value && !/\s$/.test(input.value) ? " " : "";
    input.value = (input.value + space + text).slice(0, input.maxLength);
    updateControls();
    input.focus();
  },
});

const wake = installWakeWord({
  indicator: byId("wake-indicator"),
  meter: byId("wake-meter-fill"),
  label: byId("wake-label"),
  busy: () => Boolean(pendingMessage) || loadingHistory || computer.active() || computer.reviewing()
    || voiceState !== "idle" || Boolean(input.value.trim()),
  onState: (state) => {
    if (state === "recording") voicePlayback.stop();
  },
  onError: inform,
  onText: (text) => {
    // Hands-free: the request heard after "Hey Jarvis" is sent as soon as it is transcribed.
    if (hashView() !== "chat") location.hash = "chat";
    input.value = text.slice(0, input.maxLength);
    updateControls();
    if (send.disabled) return;
    wakeRequest = true;
    composer.requestSubmit();
  },
});

byId("copy-diagnostics").addEventListener("click", async () => {
  const feedback = byId("diagnostics-feedback");
  try {
    const { report } = await request("/api/diagnostics");
    await navigator.clipboard.writeText(report);
    feedback.textContent = "Copied. Paste it into a message.";
    feedback.dataset.error = "false";
  } catch (error) {
    feedback.textContent = error.message || "Could not copy the report.";
    feedback.dataset.error = "true";
  }
  feedback.hidden = false;
});

// Esc cuts off a spoken answer and any hands-free listening.
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || !(voicePlayback.speaking() || wake.listening())) return;
  voicePlayback.stop();
  wake.cancel();
});

function hashView() {
  const route = location.hash.slice(1);
  return ["chat", "plugins", "settings"].includes(route) ? route : "chat";
}

function selectSettingsSection(id) {
  for (const control of settingsSections) {
    const panel = byId(control.getAttribute("aria-controls"));
    panel.hidden = panel.id !== id;
    if (panel.hidden) control.removeAttribute("aria-current");
    else control.setAttribute("aria-current", "page");
  }
}

for (const control of settingsSections) {
  control.addEventListener("click", () => selectSettingsSection(control.getAttribute("aria-controls")));
}
for (const link of document.querySelectorAll('a[href="#settings"]')) {
  link.setAttribute("aria-haspopup", "dialog");
  link.addEventListener("click", (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    settingsOpener = link;
    const section = link.dataset.settingsSection === "connections" ? "connections-section" : "preferences-section";
    selectSettingsSection(section);
    if (location.hash !== "#settings") history.pushState({ jarvisSettingsFrom: currentView }, "", "#settings");
    showView("settings");
  });
}
byId("settings-close").addEventListener("click", () => settingsDialog.close());
settingsDialog.addEventListener("click", (event) => {
  if (event.target === settingsDialog) settingsDialog.close();
});
settingsDialog.addEventListener("close", () => {
  if (settingsDialog.open) return;
  keyInput.value = "";
  showKeyFeedback("");
  updateKeyControls();
  if (location.hash === "#settings") {
    if (history.state?.jarvisSettingsFrom) history.back();
    else history.replaceState(history.state, "", "#" + currentView);
  }
  const opener = settingsOpener ?? views[currentView].tab;
  (opener.closest("[inert], [hidden]") || !opener.getClientRects().length ? menu : opener).focus();
  settingsOpener = null;
});

window.addEventListener("hashchange", (event) => {
  if (location.hash !== "#main") showView(hashView(), !event.oldURL.endsWith("#settings"));
});
for (const [name, { tab }] of Object.entries(views)) {
  tab.addEventListener("click", () => {
    if (location.hash === tab.hash) showView(name, true);
  });
}
showView(hashView());

const setupHiddenKey = "jarvis-lite-setup-hidden";

function renderSetup(keyConfigured) {
  let dismissed = false;
  try {
    dismissed = localStorage.getItem(setupHiddenKey) === "1";
  } catch {
    // Without storage the guide simply stays available.
  }
  // The key step is required, so the guide stays until a key is saved.
  byId("setup-card").hidden = keyConfigured && dismissed;
  byId("setup-key-done").hidden = !keyConfigured;
  byId("setup-key-step").querySelector(".setup-actions").hidden = keyConfigured;
  byId("setup-dismiss").hidden = !keyConfigured;
}

byId("setup-dismiss").addEventListener("click", () => {
  try {
    localStorage.setItem(setupHiddenKey, "1");
  } catch {
    // Hidden for this session only.
  }
  byId("setup-card").hidden = true;
  input.focus();
});

function renderKeyStatus({ configured, key_source: source }) {
  renderSetup(Boolean(configured));
  const state = configured ? "configured" : "missing";
  byId("provider-status").textContent = configured ? "Key configured" : "Connect NVIDIA";
  byId("provider-control").hidden = configured;
  byId("model-picker-button").hidden = !configured;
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
    if (settingsDialog.open) showKeyFeedback("Key saved. Lite will use it for your next message.");
  } catch (error) {
    if (settingsDialog.open) showKeyFeedback(error.message, true);
  } finally {
    keySaving = false;
    updateKeyControls();
  }
});

function renderVoiceStatus(status, enabled = status.voice) {
  voiceAvailable = status.voice;
  voicePlaybackAvailable = Boolean(status.voice_playback);
  byId("voice-description").textContent = voiceAvailable
    ? "Show the microphone in the composer." : "Enable Voice in Plugins to use the microphone.";
  byId("voice-plugin-status").textContent = voiceAvailable
    ? "Use the microphone in chat. Whisper transcribes locally and puts the text in your draft."
    : enabled ? "Faster Whisper is unavailable. Install the Lite voice requirements when running from source."
      : "Voice is off.";
  applyPreferences();
}

const naturalVoice = installNaturalVoice({ request });

async function refreshVoice(enabled) {
  // Turning on Voice or Hey Jarvis may start the natural-voice download.
  void naturalVoice.refresh();
  if (!enabled) {
    cancelVoice();
    voicePlayback.stop();
    renderVoiceStatus({ voice: false });
    return;
  }
  try {
    renderVoiceStatus(await request("/api/status"), true);
  } catch (error) {
    byId("voice-plugin-status").textContent = error.message;
  }
}

async function loadStatus() {
  const version = keyStateVersion;
  try {
    const status = await request("/api/status");
    if (version === keyStateVersion) renderKeyStatus(status);
    modelPicker.setModel(status.model);
    renderVoiceStatus(status);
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
    const { conversations: saved, folders } = await request("/api/conversations");
    chatList.setFolders(folders);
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
