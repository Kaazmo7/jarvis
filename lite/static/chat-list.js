// Recents, folders and the Archived view, with each chat's Move / Archive / Delete menu.
const collapsedKey = "jarvis-lite-collapsed-folders";
const svg = (paths) => `<svg viewBox="0 0 24 24" aria-hidden="true">${paths}</svg>`;
const icons = {
  more: svg('<circle cx="5.5" cy="12" r=".9"/><circle cx="12" cy="12" r=".9"/><circle cx="18.5" cy="12" r=".9"/>'),
  folder: svg('<path d="M3.5 7.2a2 2 0 0 1 2-2h4l2 2.3h7a2 2 0 0 1 2 2v8.3a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2Z"/>'),
  chevron: svg('<path d="m9 6 6 6-6 6"/>'),
};

export function installChatList({ request, getConversations, setConversations, onOpen, onDeleted, onRender, dateFormat, inform }) {
  const byId = (id) => document.getElementById(id);
  const list = byId("history-list");
  const heading = byId("history-heading");
  const empty = byId("history-empty");
  const foldersSection = byId("folders-section");
  const folderList = byId("folder-list");
  const newFolder = byId("new-folder");
  const archivedToggle = byId("archived-toggle");
  const menu = byId("chat-menu");
  const confirmDialog = byId("chat-confirm");
  const folderDialog = byId("folder-dialog");
  const folderForm = byId("folder-form");
  const folderName = byId("folder-name");

  let folders = [];
  let archived = null; // null while the Archived view is closed
  let currentId = null;
  let menuTrigger = null;
  let collapsed = new Set();
  try {
    collapsed = new Set(JSON.parse(localStorage.getItem(collapsedKey) ?? "[]"));
  } catch {
    // Folders start expanded when storage is unavailable.
  }

  function chatRow(item, inArchive) {
    const row = document.createElement("li");
    row.className = "history-chat";
    row.dataset.title = item.title;
    const open = document.createElement("button");
    open.type = "button";
    open.className = "history-open";
    if (item.id === currentId) open.setAttribute("aria-current", "true");
    const label = document.createElement("span");
    label.textContent = item.title;
    const updated = document.createElement("small");
    updated.textContent = dateFormat.format(new Date(item.updated_at));
    open.append(label, updated);
    open.addEventListener("click", () => onOpen(item.id));

    const more = document.createElement("button");
    more.type = "button";
    more.className = "history-more";
    more.innerHTML = icons.more;
    more.setAttribute("aria-label", "Options for " + item.title);
    more.setAttribute("aria-haspopup", "menu");
    more.setAttribute("aria-expanded", "false");
    more.title = "More options";
    more.addEventListener("click", () => openMenu(more, inArchive ? archivedItems(item) : chatItems(item)));
    row.append(open, more);
    return row;
  }

  function folderGroup(folder, chats) {
    const group = document.createElement("li");
    group.className = "history-folder";
    group.dataset.collapsed = String(collapsed.has(folder.id));
    const head = document.createElement("div");
    head.className = "history-folder-head";
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "history-folder-toggle";
    toggle.setAttribute("aria-expanded", String(!collapsed.has(folder.id)));
    toggle.innerHTML = icons.chevron + icons.folder;
    const name = document.createElement("span");
    name.textContent = folder.name;
    const count = document.createElement("small");
    count.textContent = String(chats.length);
    count.setAttribute("aria-label", chats.length === 1 ? "1 chat" : chats.length + " chats");
    toggle.append(name, count);
    toggle.addEventListener("click", () => {
      if (collapsed.has(folder.id)) collapsed.delete(folder.id);
      else collapsed.add(folder.id);
      try {
        localStorage.setItem(collapsedKey, JSON.stringify([...collapsed]));
      } catch {
        // Collapsing still works for this visit.
      }
      render();
    });
    const more = document.createElement("button");
    more.type = "button";
    more.className = "history-more";
    more.innerHTML = icons.more;
    more.setAttribute("aria-label", "Options for folder " + folder.name);
    more.setAttribute("aria-haspopup", "menu");
    more.setAttribute("aria-expanded", "false");
    more.title = "Folder options";
    more.addEventListener("click", () => openMenu(more, [
      { label: "Rename folder", run: () => renameFolder(folder) },
      { label: "Delete folder", danger: true, run: () => deleteFolder(folder) },
    ]));
    head.append(toggle, more);
    const inner = document.createElement("ul");
    inner.setAttribute("aria-label", folder.name);
    inner.append(...chats.map((item) => chatRow(item, false)));
    if (!chats.length) {
      const hint = document.createElement("li");
      hint.className = "history-folder-empty";
      hint.textContent = "No chats yet. Use a chat's menu to move it here.";
      inner.append(hint);
    }
    group.append(head, inner);
    return group;
  }

  function render(id = currentId) {
    currentId = id;
    closeMenu(false);
    const inArchive = archived !== null;
    heading.textContent = inArchive ? "Archived" : "Recents";
    archivedToggle.setAttribute("aria-pressed", String(inArchive));
    archivedToggle.querySelector("span").textContent = inArchive ? "Back to chats" : "Archived chats";
    foldersSection.hidden = inArchive;
    empty.textContent = inArchive ? "No archived chats." : "Your chats will appear here.";
    if (inArchive) {
      folderList.replaceChildren();
      list.replaceChildren(...archived.map((item) => chatRow(item, true)));
      onRender();
      return;
    }
    const conversations = getConversations();
    const known = new Set(folders.map((folder) => folder.id));
    folderList.replaceChildren(...folders.map((folder) => folderGroup(
      folder, conversations.filter((item) => item.folder_id === folder.id),
    )));
    folderList.hidden = !folders.length;
    list.replaceChildren(...conversations
      .filter((item) => !item.folder_id || !known.has(item.folder_id))
      .map((item) => chatRow(item, false)));
    onRender();
  }

  function chatItems(item) {
    const items = [{ heading: "Move to folder" }];
    for (const folder of folders) {
      items.push({
        label: folder.name, checked: item.folder_id === folder.id,
        run: () => item.folder_id !== folder.id && update(item, { folder_id: folder.id }),
      });
    }
    if (item.folder_id) items.push({ label: "Remove from folder", run: () => update(item, { folder_id: null }) });
    items.push({ label: "New folder…", run: async () => {
      const folder = await createFolder();
      if (folder) await update(item, { folder_id: folder.id });
    } });
    items.push({ separator: true });
    items.push({ label: "Archive", run: () => update(item, { archived: true }) });
    items.push({ label: "Delete", danger: true, run: () => remove(item) });
    return items;
  }

  function archivedItems(item) {
    return [
      { label: "Restore", run: () => update(item, { archived: false }) },
      { label: "Delete", danger: true, run: () => remove(item) },
    ];
  }

  function openMenu(trigger, items) {
    const reopen = menuTrigger === trigger;
    closeMenu(false);
    if (reopen) return;
    menuTrigger = trigger;
    trigger.setAttribute("aria-expanded", "true");
    menu.replaceChildren(...items.map((item) => {
      if (item.separator) {
        const line = document.createElement("div");
        line.setAttribute("role", "separator");
        return line;
      }
      if (item.heading) {
        const label = document.createElement("div");
        label.className = "chat-menu-heading";
        label.setAttribute("role", "presentation");
        label.textContent = item.heading;
        return label;
      }
      const button = document.createElement("button");
      button.type = "button";
      button.setAttribute("role", item.checked === undefined ? "menuitem" : "menuitemradio");
      if (item.checked !== undefined) button.setAttribute("aria-checked", String(item.checked));
      if (item.danger) button.className = "danger";
      button.textContent = item.label;
      button.tabIndex = -1;
      button.addEventListener("click", () => {
        closeMenu(false);
        void Promise.resolve(item.run()).catch((error) => inform(error.message));
      });
      return button;
    }));
    menu.hidden = false;
    const box = trigger.getBoundingClientRect();
    const height = menu.offsetHeight;
    const below = box.bottom + 4 + height <= innerHeight - 8;
    menu.style.top = Math.max(8, below ? box.bottom + 4 : box.top - 4 - height) + "px";
    menu.style.left = Math.max(8, Math.min(box.right - menu.offsetWidth, innerWidth - menu.offsetWidth - 8)) + "px";
    menu.querySelector("button")?.focus();
  }

  function closeMenu(restoreFocus = true) {
    if (!menuTrigger) return;
    menu.hidden = true;
    menuTrigger.setAttribute("aria-expanded", "false");
    if (restoreFocus && menuTrigger.isConnected) menuTrigger.focus();
    menuTrigger = null;
  }

  menu.addEventListener("keydown", (event) => {
    const buttons = [...menu.querySelectorAll("button")];
    const index = buttons.indexOf(document.activeElement);
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      closeMenu();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      buttons[(index + step + buttons.length) % buttons.length].focus();
    } else if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      (event.key === "Home" ? buttons[0] : buttons.at(-1)).focus();
    } else if (event.key === "Tab") {
      closeMenu();
    }
  });
  document.addEventListener("pointerdown", (event) => {
    if (menuTrigger && !menu.contains(event.target) && !menuTrigger.contains(event.target)) closeMenu(false);
  });
  addEventListener("resize", () => closeMenu(false));
  list.closest(".history-scroll").addEventListener("scroll", () => closeMenu(false));

  async function update(item, changes) {
    const { conversation } = await request("/api/conversations/" + encodeURIComponent(item.id), {
      method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes),
    });
    if (archived !== null) archived = archived.filter((entry) => entry.id !== item.id);
    const others = getConversations().filter((entry) => entry.id !== item.id);
    if (!conversation.archived_at) {
      others.push(conversation);
      others.sort((a, b) => b.updated_at.localeCompare(a.updated_at) || a.id.localeCompare(b.id));
    }
    setConversations(others);
  }

  async function remove(item) {
    const confirmed = await confirm(
      "Delete chat?",
      "“" + item.title + "” and all of its messages will be permanently deleted from this device.",
      "Delete",
    );
    if (!confirmed) return;
    await request("/api/conversations/" + encodeURIComponent(item.id), { method: "DELETE" });
    if (archived !== null) archived = archived.filter((entry) => entry.id !== item.id);
    setConversations(getConversations().filter((entry) => entry.id !== item.id));
    onDeleted(item.id);
  }

  function confirm(title, body, action) {
    byId("chat-confirm-title").textContent = title;
    byId("chat-confirm-body").textContent = body;
    byId("chat-confirm-action").textContent = action;
    confirmDialog.returnValue = "";
    confirmDialog.showModal();
    byId("chat-confirm-cancel").focus();
    return new Promise((resolve) => {
      confirmDialog.addEventListener("close", () => resolve(confirmDialog.returnValue === "confirm"), { once: true });
    });
  }

  function askName(title, value) {
    byId("folder-dialog-title").textContent = title;
    folderName.value = value;
    folderDialog.returnValue = "";
    folderDialog.showModal();
    folderName.select();
    return new Promise((resolve) => {
      folderDialog.addEventListener("close", () => {
        const name = folderName.value.trim();
        resolve(folderDialog.returnValue === "save" && name ? name : null);
      }, { once: true });
    });
  }

  folderForm.addEventListener("submit", (event) => {
    event.preventDefault();
    if (folderName.value.trim()) folderDialog.close("save");
  });
  byId("folder-cancel").addEventListener("click", () => folderDialog.close());

  const sortFolders = () => folders.sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" }));

  async function createFolder() {
    const name = await askName("New folder", "");
    if (!name) return null;
    const { folder } = await request("/api/folders", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }),
    });
    folders.push(folder);
    sortFolders();
    render();
    return folder;
  }

  async function renameFolder(folder) {
    const name = await askName("Rename folder", folder.name);
    if (!name || name === folder.name) return;
    const { folder: renamed } = await request("/api/folders/" + encodeURIComponent(folder.id), {
      method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }),
    });
    folders = folders.map((entry) => entry.id === folder.id ? renamed : entry);
    sortFolders();
    render();
  }

  async function deleteFolder(folder) {
    const confirmed = await confirm(
      "Delete folder?",
      "“" + folder.name + "” will be removed. Its chats are kept and move back to Recents.",
      "Delete folder",
    );
    if (!confirmed) return;
    await request("/api/folders/" + encodeURIComponent(folder.id), { method: "DELETE" });
    folders = folders.filter((entry) => entry.id !== folder.id);
    collapsed.delete(folder.id);
    setConversations(getConversations().map((item) => item.folder_id === folder.id ? { ...item, folder_id: null } : item));
  }

  newFolder.addEventListener("click", () => void createFolder().catch((error) => inform(error.message)));
  archivedToggle.addEventListener("click", async () => {
    if (archived !== null) {
      archived = null;
      render();
      return;
    }
    try {
      archived = (await request("/api/conversations?archived=true")).conversations;
      render();
    } catch (error) {
      inform(error.message);
    }
  });

  return {
    render,
    setFolders(saved) {
      folders = saved;
      render();
    },
  };
}
