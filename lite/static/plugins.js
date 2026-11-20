import { installGoogleWorkspace } from "./google-workspace.js";

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(text, action, primary = false) {
  const control = element("button", text, primary ? "plugin-button plugin-primary" : "plugin-button");
  control.type = "button";
  control.addEventListener("click", action);
  return control;
}

const jsonOptions = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export function installPlugins({ request, insertIntoChat, previewNote }) {
  const get = (id) => document.getElementById(id);
  const catalog = get("plugin-catalog");
  const workspace = get("plugin-workspace");
  const feedback = get("plugin-feedback");
  const editor = get("plugin-editor");
  const fields = get("plugin-fields");
  const title = get("plugin-title");
  const content = get("plugin-content");
  const add = get("plugin-new");
  const save = get("plugin-save");
  const insert = get("plugin-insert");
  const remove = get("plugin-delete");
  const list = get("plugin-entry-list");
  const connectors = new Map([["google-workspace", installGoogleWorkspace({ request })]]);
  let plugins = [];
  let active = null;
  let entries = [];
  let selected = null;
  let busy = false;
  let loaded = false;

  function notice(text, error = false) {
    feedback.textContent = text;
    feedback.dataset.error = String(error);
    feedback.hidden = !text;
  }

  function updateEditor() {
    fields.disabled = busy;
    add.disabled = busy;
    save.disabled = !title.value.trim() || !content.value.trim();
    insert.disabled = !content.value.trim() || Boolean(active?.mention && (!selected || isDraftDirty()));
    remove.hidden = !selected;
  }

  function editEntry(entry = null, focus = false) {
    selected = entry;
    title.value = entry?.title ?? "";
    content.value = entry?.content ?? "";
    if (focus && !get("plugins-pane").hidden) title.focus();
    updateEditor();
  }

  function isDraftDirty() {
    return title.value !== (selected?.title ?? "") || content.value !== (selected?.content ?? "");
  }

  function canLeaveDraft() {
    return active?.kind !== "entries" || !isDraftDirty() || window.confirm("Discard unsaved changes?");
  }

  function renderWorkspace() {
    workspace.hidden = active?.kind !== "entries";
    for (const [id, connector] of connectors) {
      if (id !== active?.id) connector.hide();
    }
    if (workspace.hidden) return;
    const name = active.entry_label;
    get("plugin-workspace-heading").textContent = active.name;
    get("plugin-entries-heading").textContent = "Saved " + active.entries_label;
    get("plugin-entries-empty").hidden = entries.length > 0;
    get("plugin-content-label").textContent = active.content_label;
    add.textContent = "New " + name;
    save.textContent = "Save " + name;
    list.replaceChildren(...entries.map((entry) => {
      const row = element("li");
      const item = button(entry.title, () => {
        if (selected?.id === entry.id || !canLeaveDraft()) return;
        notice("");
        editEntry(entry);
        renderWorkspace();
        title.focus();
      });
      item.disabled = busy;
      if (selected?.id === entry.id) item.setAttribute("aria-current", "true");
      row.append(item);
      return row;
    }));
    updateEditor();
  }

  function renderCatalog() {
    if (!loaded) return;
    catalog.replaceChildren(...plugins.map((plugin) => {
      const card = element("article", "", "plugin-card");
      const heading = element("div", "", "plugin-card-heading");
      const name = element("h2", plugin.name);
      const state = element("span", plugin.enabled ? "Enabled" : "Off", "plugin-state");
      state.dataset.enabled = String(plugin.enabled);
      heading.append(name, state);
      const actions = element("div", "", "plugin-card-actions");
      const control = plugin.kind === "entries" ? title : connectors.get(plugin.id)?.heading;
      if (plugin.enabled && control) {
        const open = button("Open", () => {
          if (active?.id === plugin.id) {
            control.focus();
          } else if (canLeaveDraft()) {
            void perform(() => openPlugin(plugin), control);
          }
        }, true);
        open.setAttribute("aria-label", "Open " + plugin.name);
        open.disabled = busy;
        actions.append(open);
      }
      const toggleLabel = plugin.enabled ? "Disable" : "Enable";
      const toggle = button(toggleLabel, () => {
        if ((!plugin.enabled || active?.id === plugin.id) && !canLeaveDraft()) return;
        void perform(() => setEnabled(plugin), plugin.enabled ? null : control);
      }, !plugin.enabled);
      toggle.setAttribute("aria-label", toggleLabel + " " + plugin.name);
      toggle.disabled = busy;
      actions.append(toggle);
      card.append(heading, element("p", plugin.description), actions);
      return card;
    }));
  }

  async function perform(action, focus = null) {
    if (busy) return;
    busy = true;
    notice("");
    renderCatalog();
    renderWorkspace();
    let succeeded = false;
    try {
      await action();
      succeeded = true;
    } catch (error) {
      notice(error.message, true);
    } finally {
      busy = false;
      renderCatalog();
      renderWorkspace();
      if (succeeded && focus && !get("plugins-pane").hidden) focus.focus();
    }
  }

  const entriesUrl = (plugin) => "/api/plugins/" + encodeURIComponent(plugin.id) + "/entries";

  async function openPlugin(plugin) {
    if (plugin.kind !== "entries") {
      const connector = connectors.get(plugin.id);
      if (!connector) return;
      await connector.show(plugin);
      active = plugin;
      return;
    }
    const data = await request(entriesUrl(plugin));
    active = plugin;
    entries = data.entries;
    editEntry();
  }

  async function setEnabled(plugin) {
    const { plugin: changed } = await request(
      "/api/plugins/" + encodeURIComponent(plugin.id),
      jsonOptions("PUT", { enabled: !plugin.enabled }),
    );
    plugins = plugins.map((item) => item.id === changed.id ? changed : item);
    if (changed.enabled) {
      await openPlugin(changed);
    } else if (active?.id === changed.id) {
      active = null;
      entries = [];
      editEntry();
    }
    notice(changed.name + (changed.enabled ? " enabled." : " disabled."));
  }

  add.addEventListener("click", () => {
    if (!canLeaveDraft()) return;
    notice("");
    editEntry(null, true);
    renderWorkspace();
  });

  editor.addEventListener("input", updateEditor);
  editor.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!active || save.disabled || busy) return;
    void perform(async () => {
      const path = entriesUrl(active) + (selected ? "/" + encodeURIComponent(selected.id) : "");
      const { entry } = await request(path, jsonOptions(selected ? "PUT" : "POST", {
        title: title.value.trim(),
        content: content.value.trim(),
      }));
      entries = [entry, ...entries.filter((item) => item.id !== entry.id)];
      editEntry(entry);
      notice("Saved on this device.");
    }, title);
  });

  insert.addEventListener("click", () => {
    if (busy || insert.disabled) return;
    const error = active.mention ? previewNote(active, selected) : insertIntoChat(content.value.trim());
    if (error) notice(error, true);
  });

  remove.addEventListener("click", () => {
    if (!active || !selected || busy || !window.confirm("Delete this " + active.entry_label + "?")) return;
    void perform(async () => {
      await request(entriesUrl(active) + "/" + encodeURIComponent(selected.id), { method: "DELETE" });
      entries = entries.filter((item) => item.id !== selected.id);
      editEntry();
      notice("Deleted.");
    }, title);
  });

  async function show() {
    if (busy) return;
    if (!loaded) catalog.textContent = "Loading plugins…";
    await perform(async () => {
      const result = await request("/api/plugins");
      plugins = result.plugins;
      loaded = true;
      if (active) {
        active = plugins.find((plugin) => plugin.id === active.id && plugin.enabled) ?? null;
        if (!active) editEntry();
      }
    });
    if (!loaded) catalog.replaceChildren(button("Try again", () => void show()));
  }

  async function available() {
    if (loaded) return plugins;
    const result = await request("/api/plugins");
    return result.plugins;
  }

  // Open a write that Jarvis drafted in chat in its plugin's own review dialog.
  const review = (proposal, onDone) => connectors.get(proposal.plugin)?.review?.(proposal, onDone) ?? false;

  return { show, available, review };
}
