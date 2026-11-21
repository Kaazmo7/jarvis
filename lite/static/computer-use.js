const ACTIVE = new Set(["running", "approval", "committing"]);
const BASE = "/api/plugins/computer-use/task";
const LAUNCH_APPS = {
  excel: ["excel", "Microsoft Excel"],
  "microsoft excel": ["excel", "Microsoft Excel"],
  calculator: ["calculator", "Calculator"],
  notepad: ["notepad", "Notepad"],
  "file explorer": ["explorer", "File Explorer"],
};

export function appLaunchRequest(draft) {
  const match = draft.trim().match(/^(?:(?:can|could|would|will) you )?(?:please )?(?:open|launch|start) (microsoft excel|excel|calculator|notepad|file explorer)(?: for me)?(?: please)?[.!?]*$/i);
  return match ? LAUNCH_APPS[match[1].toLowerCase()] : null;
}
const STATE_TEXT = {
  running: "Jarvis is working on this task.",
  approval: "Jarvis paused for your approval.",
  committing: "Completing the approved action.",
  done: "Task finished.",
  stopped: "Task stopped.",
  failed: "Task ended with an error.",
};

export function installComputerUse({ request, input, onChange, onStarted, onComplete }) {
  const get = (id) => document.getElementById(id);
  const workspace = get("computer-workspace");
  const review = get("computer-review");
  const menu = get("add-computer-use");
  const mode = get("computer-mode");
  const dismiss = get("computer-dismiss");
  const start = get("computer-start");
  const stop = get("computer-stop");
  const status = get("computer-status");
  const approval = get("computer-approval");
  const approvalTitle = get("computer-approval-title");
  const details = get("computer-approval-fields");
  const allow = get("computer-allow");
  const deny = get("computer-deny");
  const activity = get("computer-activity");
  const result = get("computer-result");
  const outputs = get("computer-outputs");
  let task;
  let available = false;
  let busy = false;
  let timer;
  let generation = 0;
  let renderedApproval;
  let submittedApproval;
  let renderedActivity = "";
  let renderedFiles = "";
  let selected = false;
  let prepared;
  let dismissedId;
  let deliveredId;
  let follow = false;

  function render() {
    const active = ACTIVE.has(task?.state);
    workspace.hidden = !prepared && !active && (!task || task.id === dismissedId);
    review.hidden = !prepared;
    menu.hidden = !available;
    mode.hidden = !selected;
    mode.disabled = busy || active;
    start.disabled = busy || !available;
    stop.hidden = !active;
    stop.disabled = busy;
    const next = task?.approval;
    approval.hidden = !next;
    allow.disabled = deny.disabled = busy || next?.id === submittedApproval;
    if (next && next.id !== renderedApproval) {
      approvalTitle.textContent = next.title;
      details.replaceChildren(...Object.entries(next.fields).flatMap(([label, value]) => {
        const term = document.createElement("dt");
        const definition = document.createElement("dd");
        term.textContent = label;
        definition.textContent = value;
        return [term, definition];
      }));
      renderedApproval = next.id;
      if (workspace.getClientRects().length) approvalTitle.focus();
    }
    const signature = JSON.stringify(task?.activity ?? []);
    if (signature !== renderedActivity) {
      activity.replaceChildren(...(task?.activity ?? []).map((entry) => {
        const row = document.createElement("li");
        row.textContent = entry;
        return row;
      }));
      renderedActivity = signature;
    }
    result.hidden = !task?.result || Boolean(task.conversation_id) || Boolean(prepared);
    result.textContent = result.hidden ? "" : task.result;
    const files = task?.files ?? [];
    outputs.hidden = !files.length || Boolean(prepared);
    const fileSignature = JSON.stringify(files);
    if (fileSignature !== renderedFiles) {
      outputs.replaceChildren(...files.map((file) => {
        const item = document.createElement("li");
        const link = document.createElement("a");
        link.download = file.name;
        link.href = file.url;
        link.textContent = `Download ${file.name}`;
        item.append(link);
        return item;
      }));
      renderedFiles = fileSignature;
    }
    get("computer-log").hidden = !task?.activity?.length || Boolean(prepared);
    dismiss.hidden = !task || active || Boolean(prepared);
    document.title = next ? "Jarvis Lite · Approval needed" : active ? "Jarvis Lite · Computer task" : "Jarvis Lite";
    onChange();
  }

  async function refresh() {
    const version = ++generation;
    clearTimeout(timer);
    try {
      const snapshot = await request(BASE);
      if (version !== generation) return;
      task = snapshot.task;
      available = snapshot.available;
      if (!available) {
        selected = false;
        prepared = undefined;
      }
      if (ACTIVE.has(task?.state)) follow = true;
      const outcome = { partial: "Task partly completed.", blocked: "Task blocked." };
      const message = task ? (outcome[task.outcome] ?? STATE_TEXT[task.state]) : available ? "" : "Enable Computer Use in Jarvis Lite on Windows.";
      if (status.textContent !== message) status.textContent = message;
      render();
      if (follow && task?.state === "done" && task.conversation_id && task.id !== deliveredId) {
        deliveredId = task.id;
        follow = false;
        onComplete(task.conversation_id);
      }
    } catch (error) {
      if (version === generation) status.textContent = error.message;
    } finally {
      if (version === generation && ACTIVE.has(task?.state)) timer = setTimeout(refresh, 900);
    }
  }

  async function update(path, body, localUpdate) {
    if (busy) return;
    busy = true;
    generation += 1;
    clearTimeout(timer);
    render();
    try {
      const response = await request(path, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: body && JSON.stringify(body),
      });
      localUpdate(response);
      await refresh();
    } catch (error) {
      status.textContent = error.message;
      if (ACTIVE.has(task?.state)) timer = setTimeout(refresh, 900);
    } finally {
      busy = false;
      render();
    }
  }

  menu.addEventListener("click", () => {
    get("composer-add-menu").hidePopover();
    selected = true;
    render();
    input.focus();
  });
  mode.addEventListener("click", () => {
    selected = false;
    prepared = undefined;
    render();
    input.focus();
  });
  get("computer-cancel").addEventListener("click", () => {
    if (busy) return;
    prepared = undefined;
    render();
    input.focus();
  });
  dismiss.addEventListener("click", () => {
    dismissedId = task?.id;
    render();
  });
  start.addEventListener("click", () => {
    if (prepared) void update(BASE, prepared, (next) => {
      prepared = undefined;
      selected = false;
      task = next;
      follow = true;
      onStarted();
    });
  });
  stop.addEventListener("click", () => {
    if (task) void update(`${BASE}/${task.id}/stop`, null, (next) => { task = next; });
  });
  function respond(proceed) {
    const id = task?.approval?.id;
    if (id && id !== submittedApproval) {
      void update(`${BASE}/${task.id}/approval/${id}`, { allow: proceed }, () => { submittedApproval = id; });
    }
  }
  allow.addEventListener("click", () => respond(true));
  deny.addEventListener("click", () => respond(false));

  void refresh();
  return {
    refresh,
    available: () => available,
    selected: () => selected,
    active: () => ACTIVE.has(task?.state),
    reviewing: () => Boolean(prepared),
    pendingText: () => ACTIVE.has(task?.state) ? task.instruction : "",
    prepare(data, appLabel, purpose) {
      prepared = data;
      get("computer-task-preview").textContent = data.file_context
        ? `${data.task}\n\nAttached: ${data.file_context.title}` : data.task;
      get("computer-review-disclosure").hidden = Boolean(appLabel);
      const description = get("computer-launch-description");
      description.hidden = !appLabel && !purpose;
      description.textContent = appLabel ? `Jarvis will ask Windows to open ${appLabel}.` : purpose ? `Suggested task: ${purpose}` : "";
      status.textContent = "";
      render();
      (purpose ? get("computer-cancel") : start).focus();
    },
    resetReview() {
      prepared = undefined;
      selected = false;
      if (!ACTIVE.has(task?.state)) dismissedId = task?.id;
      render();
    },
  };
}
