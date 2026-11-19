const storageKey = "jarvis-lite-sidebar-collapsed";

export function installSidebar({ sidebar, button, scrim, workspace, mobile }) {
  const shell = workspace.closest(".shell");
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
    sidebar.inert = !expanded;
    workspace.inert = drawer && expanded;
    scrim.hidden = !drawer || !expanded;
    button.setAttribute("aria-expanded", String(expanded));
    const label = expanded ? (drawer ? "Close sidebar" : "Collapse sidebar") : "Open sidebar";
    button.setAttribute("aria-label", label);
    button.title = label;
  }

  function closeDrawer(focus = false) {
    if (!drawerOpen) return;
    drawerOpen = false;
    render();
    if (focus) button.focus();
  }

  button.addEventListener("click", () => {
    if (mobile.matches) {
      drawerOpen = !drawerOpen;
      render();
      if (drawerOpen) sidebar.querySelector("button:not(:disabled), a[href]")?.focus();
    } else {
      collapsed = !collapsed;
      try {
        localStorage.setItem(storageKey, String(collapsed));
      } catch {
        // Browser storage is optional.
      }
      render();
    }
  });

  scrim.addEventListener("click", () => closeDrawer(true));
  mobile.addEventListener("change", () => {
    const focusButton = sidebar.contains(document.activeElement);
    drawerOpen = false;
    render();
    if (focusButton && sidebar.inert) button.focus();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeDrawer(true);
  });
  render();
  return { closeDrawer };
}
