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

const folderMention = { name: "Files", source: "files" };
const folderPlugin = { id: "files", name: "Files", kind: "entries", enabled: true, mentions: [folderMention] };

export function installMentions({ input, request, files, loadPlugins, onChange, isLocked }) {
  const get = (id) => document.getElementById(id);
  const picker = get("mention-picker");
  const trigger = get("attach-context");
  const menu = get("composer-add-menu");
  const pluginOptions = get("composer-plugin-options");
  const searchForm = get("mention-search");
  const dialog = get("mention-dialog");
  const queryInput = get("mention-query");
  const results = get("mention-results");
  const searchStatus = get("mention-status");
  const folderSetup = get("mention-files-setup");
  const preview = get("mention-preview");
  const previewTitle = get("mention-preview-title");
  const previewContent = get("mention-preview-content");
  const disclosure = get("mention-disclosure");
  const confirm = get("mention-confirm");
  const attachment = get("mention-attachment");
  const attachmentTitle = get("mention-attachment-title");
  const remove = get("mention-remove");
  const attachmentLabel = get("mention-attachment-label");
  const queryLabel = dialog.querySelector('label[for="mention-query"]');
  let currentPlugin = null;
  let currentMention = null;
  let approved = null;
  let selected = null;
  let stagedMatch = null;
  let uploaded = false;
  let pickerGeneration = 0;
  let searchGeneration = 0;
  let previewGeneration = 0;
  let searchTimer;

  function closeMenu() {
    if (menu.matches(":popover-open")) menu.hidePopover();
  }

  function dismissPicker() {
    pickerGeneration += 1;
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
    disclosure.textContent = entry?.truncated
      ? "Only the excerpt shown above will be sent to NVIDIA with your next message."
      : "Only this exact item will be sent to NVIDIA with your next message.";
    confirm.disabled = !entry;
  }

  function clearSearch() {
    searchGeneration += 1;
    previewGeneration += 1;
    clearTimeout(searchTimer);
    results.replaceChildren();
    searchStatus.textContent = "";
    folderSetup.hidden = true;
    select(null);
  }

  async function search(generation) {
    try {
      const isFile = currentMention.source === "files";
      const query = queryInput.value.trim();
      if (isFile && !files.hasFolder()) {
        searchStatus.textContent = "Choose a folder to find files.";
        folderSetup.hidden = false;
        return;
      }
      const { entries } = isFile ? { entries: files.find(query) } : await request(currentMention.search, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query }),
      });
      if (generation !== searchGeneration || !dialog.open) return;
      searchStatus.textContent = isFile && entries.length === 30
        ? "Showing up to 30 files. Search by name or path to narrow the results."
        : entries.length ? `${entries.length} ${entries.length === 1 ? "match" : "matches"}`
          : isFile ? "No supported files match. Try a PDF, Office document, or text file." : "No matching entries.";
      results.replaceChildren(...entries.map((entry) => {
        const row = document.createElement("li");
        const choice = option(entry.title, async () => {
          for (const button of results.querySelectorAll("button")) button.removeAttribute("aria-current");
          choice.setAttribute("aria-current", "true");
          const operation = ++previewGeneration;
          try {
            if (isFile) {
              select(null);
              searchStatus.textContent = "Reading file on this device…";
            }
            const item = isFile ? await files.read(entry) : entry;
            if (operation !== previewGeneration || !dialog.open) return;
            if (isFile) searchStatus.textContent = "";
            select(item);
            previewTitle.focus();
          } catch (error) {
            if (operation === previewGeneration && dialog.open) searchStatus.textContent = error.message;
          }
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
    searchStatus.textContent = currentMention.source === "files" || currentPlugin.kind === "entries"
      ? "Searching on this device…" : `Searching ${currentMention.name}…`;
    const generation = searchGeneration;
    searchTimer = setTimeout(() => void search(generation), delay);
  }

  function open(plugin, entry = null, match = null, mention = plugin.mentions[0], upload = false) {
    if (isLocked() || dialog.open) return;
    closeMenu();
    dismissPicker();
    currentPlugin = plugin;
    currentMention = mention;
    stagedMatch = match;
    uploaded = upload;
    searchForm.hidden = upload;
    get("mention-dialog-title").textContent = upload ? "Preview file" : `Find in ${mention.name}`;
    queryLabel.textContent = mention.source === "files" ? "Search by filename"
      : plugin.kind === "connector" ? `Search ${mention.name}` : "Search titles";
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

  function showPlugins() {
    closeMenu();
    dismissPicker();
    window.location.hash = "plugins";
  }

  async function showPicker() {
    const match = mentionAtCursor(input);
    if (!match || isLocked()) {
      if (!picker.hidden) dismissPicker();
      return;
    }
    const generation = ++pickerGeneration;
    picker.replaceChildren();
    picker.hidden = false;
    picker.textContent = "Finding mentions…";
    onChange();
    try {
      const plugins = [folderPlugin, ...await loadPlugins()];
      if (generation !== pickerGeneration) return;
      const matches = plugins.flatMap((plugin) => plugin.mentions
        .filter((mention) => mention.name.toLowerCase().startsWith(match.name))
        .map((mention) => ({ plugin, mention })));
      picker.replaceChildren();
      if (!matches.length) {
        dismissPicker();
        return;
      }
      const disabled = new Set();
      for (const { plugin, mention } of matches) {
        if (plugin.enabled) {
          picker.append(option(`@${mention.name}`, () => open(plugin, null, match, mention)));
        } else if (!disabled.has(plugin.id)) {
          disabled.add(plugin.id);
          picker.append(option(`Enable ${plugin.name} in Plugins`, showPlugins));
        }
      }
    } catch {
      if (generation !== pickerGeneration) return;
      if (folderMention.name.toLowerCase().startsWith(match.name)) {
        picker.replaceChildren(option("@Files", () => open(folderPlugin, null, match)));
      } else dismissPicker();
    }
  }

  function handleKeydown(event) {
    if (picker.hidden || event.isComposing) return false;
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

  menu.addEventListener("toggle", async (event) => {
    if (event.newState !== "open") return;
    if (!picker.hidden) dismissPicker();
    let plugins;
    try { plugins = await loadPlugins(); } catch { plugins = []; }
    if (!menu.matches(":popover-open")) return;
    const choices = plugins.filter((plugin) => plugin.enabled).flatMap((plugin) =>
      plugin.mentions.map((mention) => option(`Attach from ${mention.name}`, () => open(plugin, null, null, mention))));
    pluginOptions.replaceChildren(...choices, option("Manage plugins", showPlugins));
    pluginOptions.hidden = false;
  });
  get("add-file").addEventListener("click", () => { closeMenu(); files.upload(); });
  get("add-folder").addEventListener("click", () => { closeMenu(); files.choose(); });
  get("remove-folder").addEventListener("click", () => { closeMenu(); files.clear(); });
  get("browse-folder").addEventListener("click", () => open(folderPlugin));
  document.addEventListener("focusin", (event) => {
    if (!picker.hidden && event.target !== trigger && event.target !== input && !picker.contains(event.target)) dismissPicker();
  });
  document.addEventListener("pointerdown", (event) => {
    if (!picker.hidden && !trigger.contains(event.target) && event.target !== input && !picker.contains(event.target)) dismissPicker();
  });
  picker.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    event.preventDefault();
    dismissPicker();
    input.focus();
  });
  searchForm.addEventListener("submit", (event) => {
    event.preventDefault();
    queueSearch();
  });
  queryInput.addEventListener("input", () => queueSearch(180));
  folderSetup.addEventListener("click", files.choose);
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
    approved = currentMention.source === "files"
      ? { file_context: { title: selected.title, content: selected.content }, fromFolder: !uploaded }
      : { context: { source: currentMention.source, id: selected.id, version: selected.version } };
    attachmentLabel.textContent = `${currentMention.name} attached`;
    attachmentTitle.textContent = selected.title;
    attachment.hidden = false;
    remove.setAttribute("aria-label", `Remove attached ${currentMention.name} item: ${selected.title}`);
    dialog.close();
    onChange();
  });
  remove.addEventListener("click", () => {
    clearApproved();
    input.focus();
  });

  return {
    pending: () => !picker.hidden || dialog.open,
    context: () => approved?.file_context ? { file_context: approved.file_context } : approved,
    previewFile: (entry) => open(folderPlugin, entry, null, folderMention, true),
    folderChanged: (added) => {
      if (approved?.fromFolder) clearApproved();
      if (dialog.open && currentMention.source === "files" && !uploaded) queueSearch();
      else if (added) open(folderPlugin);
    },
    showPicker,
    handleKeydown,
    preview: open,
    dismiss: () => {
      closeMenu();
      if (dialog.open) dialog.close();
      if (!picker.hidden) dismissPicker();
    },
    clear: clearApproved,
  };
}
