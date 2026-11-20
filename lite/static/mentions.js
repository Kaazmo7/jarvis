function option(label, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.addEventListener("click", onClick);
  return button;
}

function mentionAtCursor(input) {
  const end = input.selectionEnd;
  if (input.selectionStart !== end) return null;
  const match = /(?:^|\s)@([\w-]*)$/u.exec(input.value.slice(0, end));
  return match ? { start: end - match[1].length - 1, end, name: match[1].toLowerCase() } : null;
}

export function installMentions({ input, request, loadPlugins, onChange, isLocked }) {
  const get = (id) => document.getElementById(id);
  const picker = get("mention-picker");
  const dialog = get("mention-dialog");
  const queryInput = get("mention-query");
  const results = get("mention-results");
  const searchStatus = get("mention-status");
  const preview = get("mention-preview");
  const previewTitle = get("mention-preview-title");
  const previewContent = get("mention-preview-content");
  const confirm = get("mention-confirm");
  const attachment = get("mention-attachment");
  const attachmentTitle = get("mention-attachment-title");
  const remove = get("mention-remove");
  let currentPlugin = null;
  let currentMatch = null;
  let approved = null;
  let selected = null;
  let stagedMatch = null;
  let pickerGeneration = 0;
  let searchGeneration = 0;
  let searchTimer;

  function dismissPicker() {
    pickerGeneration += 1;
    currentMatch = null;
    picker.hidden = true;
    picker.replaceChildren();
    onChange();
  }

  function clearApproved() {
    approved = null;
    attachment.hidden = true;
    attachmentTitle.textContent = "";
    onChange();
  }

  function select(entry) {
    selected = entry;
    preview.hidden = !entry;
    previewTitle.textContent = entry?.title ?? "";
    previewContent.textContent = entry?.content ?? "";
    confirm.disabled = !entry;
  }

  function clearSearch() {
    searchGeneration += 1;
    clearTimeout(searchTimer);
    results.replaceChildren();
    searchStatus.textContent = "";
    select(null);
  }

  async function search(generation) {
    try {
      const { entries } = await request(`/api/plugins/${encodeURIComponent(currentPlugin.id)}/search`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: queryInput.value.trim() }),
      });
      if (generation !== searchGeneration || !dialog.open) return;
      searchStatus.textContent = entries.length ? `${entries.length} ${entries.length === 1 ? "match" : "matches"}` : "No matching entries.";
      results.replaceChildren(...entries.map((entry) => {
        const row = document.createElement("li");
        const choice = option(entry.title, () => {
          for (const button of results.querySelectorAll("button")) button.removeAttribute("aria-current");
          choice.setAttribute("aria-current", "true");
          select(entry);
          previewTitle.focus();
        });
        row.append(choice);
        return row;
      }));
    } catch (error) {
      if (generation === searchGeneration && dialog.open) searchStatus.textContent = error.message;
    }
  }

  function queueSearch(delay = 0) {
    clearSearch();
    searchStatus.textContent = "Searching on this device…";
    const generation = searchGeneration;
    searchTimer = setTimeout(() => void search(generation), delay);
  }

  function open(plugin, entry = null, match = null) {
    if (isLocked() || dialog.open) return;
    dismissPicker();
    currentPlugin = plugin;
    stagedMatch = match;
    get("mention-dialog-title").textContent = `Find in ${plugin.name}`;
    queryInput.value = "";
    dialog.showModal();
    if (entry) {
      select(entry);
      previewTitle.focus();
    } else {
      queryInput.focus();
      queueSearch();
    }
  }

  async function showPicker() {
    const match = mentionAtCursor(input);
    if (!match || isLocked()) {
      if (currentMatch) dismissPicker();
      return;
    }
    const generation = ++pickerGeneration;
    currentMatch = match;
    picker.replaceChildren();
    picker.hidden = false;
    picker.textContent = "Finding mentions…";
    onChange();
    try {
      const plugins = await loadPlugins();
      if (generation !== pickerGeneration) return;
      const matches = plugins.filter((plugin) => plugin.mention?.toLowerCase().startsWith(match.name));
      picker.replaceChildren();
      if (!matches.length) {
        dismissPicker();
        return;
      }
      for (const plugin of matches) {
        if (plugin.enabled) {
          picker.append(option(`@${plugin.mention}`, () => open(plugin, null, match)));
        } else {
          picker.append(option(`Enable ${plugin.name} in Plugins`, () => {
            dismissPicker();
            window.location.hash = "plugins";
          }));
        }
      }
    } catch {
      if (generation === pickerGeneration) dismissPicker();
    }
  }

  function handleKeydown(event) {
    if (!currentMatch || event.isComposing) return false;
    if (event.key === "Escape") {
      event.preventDefault();
      dismissPicker();
    } else if ((event.key === "Enter" && !event.shiftKey) || event.key === "ArrowDown") {
      event.preventDefault();
      const first = picker.querySelector("button");
      if (event.key === "Enter") first?.click();
      else first?.focus();
    } else {
      return false;
    }
    return true;
  }

  picker.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    event.preventDefault();
    dismissPicker();
    input.focus();
  });
  get("mention-search").addEventListener("submit", (event) => {
    event.preventDefault();
    queueSearch();
  });
  queryInput.addEventListener("input", () => queueSearch(180));
  get("mention-cancel").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => {
    clearSearch();
    if (stagedMatch) input.setRangeText("", stagedMatch.start, stagedMatch.end, "end");
    stagedMatch = null;
    onChange();
    if (!input.closest("[hidden]")) input.focus();
  });
  confirm.addEventListener("click", () => {
    if (!selected || isLocked()) return;
    approved = { id: selected.id, version: selected.version };
    attachmentTitle.textContent = selected.title;
    attachment.hidden = false;
    remove.setAttribute("aria-label", `Remove attached note: ${selected.title}`);
    dialog.close();
    onChange();
  });
  remove.addEventListener("click", () => {
    clearApproved();
    input.focus();
  });

  return {
    pending: () => Boolean(currentMatch) || dialog.open,
    context: () => approved,
    showPicker,
    handleKeydown,
    preview: open,
    dismiss: () => {
      if (dialog.open) dialog.close();
      if (currentMatch) dismissPicker();
    },
    clear: clearApproved,
  };
}
