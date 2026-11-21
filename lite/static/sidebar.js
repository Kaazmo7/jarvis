const storageKey = "jarvis-lite-sidebar-collapsed";

export function installSidebar({ sidebar, button, scrim, workspace, mobile }) {
  const shell = workspace.closest(".shell");
  const toggle = sidebar.querySelector("#sidebar-toggle");
  const search = sidebar.querySelector("#search-chats");
  const searchField = sidebar.querySelector("#history-search");
  const query = sidebar.querySelector("#history-query");
  const historyEmpty = sidebar.querySelector("#history-empty");
  const matchStatus = sidebar.querySelector("#history-match-status");
  let collapsed = false;
  let drawerOpen = false;

  try {
    collapsed = localStorage.getItem(storageKey) === "true";
  } catch {
    // Sidebar changes still work for this visit.
  }

  function render() {
    const drawer = mobile.matches;
    const expanded = drawer ? drawerOpen : !collapsed;
    shell.dataset.sidebarCollapsed = String(!drawer && collapsed);
    sidebar.dataset.open = String(drawer && expanded);
    sidebar.inert = drawer && !expanded;
    workspace.inert = drawer && expanded;
    scrim.hidden = !drawer || !expanded;
    const label = drawer ? "Close sidebar" : collapsed ? "Expand sidebar" : "Collapse sidebar";
    toggle.setAttribute("aria-expanded", String(expanded));
    toggle.setAttribute("aria-label", label);
    toggle.title = label;
    button.setAttribute("aria-expanded", String(drawerOpen));
  }

  function closeDrawer() {
    if (!drawerOpen) return;
    drawerOpen = false;
    render();
    button.focus();
  }

  function setCollapsed(value) {
    collapsed = value;
    try {
      localStorage.setItem(storageKey, String(value));
    } catch {
      // Browser storage is optional.
    }
    render();
  }

  function filterHistory() {
    const term = query.value.trim().toLocaleLowerCase();
    const rows = sidebar.querySelectorAll(".history-chat");
    let count = 0;
    for (const row of rows) {
      row.hidden = !row.dataset.title.toLocaleLowerCase().includes(term);
      if (!row.hidden) count++;
    }
    // While searching, open folders that hold a match and hide the rest.
    for (const group of sidebar.querySelectorAll(".history-folder")) {
      group.toggleAttribute("data-searching", Boolean(term));
      group.hidden = Boolean(term) && !group.querySelector(".history-chat:not([hidden])");
    }
    historyEmpty.hidden = rows.length > 0 || Boolean(term) || sidebar.querySelector(".history-folder") !== null;
    matchStatus.textContent = term && !count ? "No matching chats." : "";
  }

  function setSearch(open) {
    searchField.hidden = !open;
    search.setAttribute("aria-expanded", String(open));
    if (open) {
      if (!mobile.matches && collapsed) setCollapsed(false);
      query.focus();
    } else {
      query.value = "";
      filterHistory();
    }
  }

  search.addEventListener("click", () => setSearch(searchField.hidden || (!mobile.matches && collapsed)));
  query.addEventListener("input", filterHistory);
  query.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    setSearch(false);
    search.focus();
  });

  button.addEventListener("click", () => {
    drawerOpen = true;
    render();
    toggle.focus();
  });
  toggle.addEventListener("click", () => {
    if (mobile.matches) closeDrawer();
    else {
      if (!collapsed) setSearch(false);
      setCollapsed(!collapsed);
    }
  });
  scrim.addEventListener("click", closeDrawer);
  mobile.addEventListener("change", () => {
    const focusButton = sidebar.contains(document.activeElement);
    drawerOpen = false;
    render();
    if (focusButton && sidebar.inert) button.focus();
    else if (focusButton && !document.activeElement.getClientRects().length) toggle.focus();
    else if (document.activeElement === button && !mobile.matches) toggle.focus();
  });
  document.addEventListener("keydown", (event) => {
    if (!drawerOpen) return;
    if (event.key === "Escape") closeDrawer();
    if (event.key !== "Tab") return;
    const visible = [...sidebar.querySelectorAll("a[href], button:enabled, input:enabled")]
      .filter((control) => control.getClientRects().length);
    const first = visible[0];
    const last = visible.at(-1);
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });
  render();
  return { closeDrawer, filterHistory };
}
