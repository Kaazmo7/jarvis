const { app, BrowserWindow, Menu, Tray, dialog, shell } = require("electron");
const { execFile, spawn } = require("node:child_process");
const path = require("node:path");
const readline = require("node:readline");
const { setTimeout: delay } = require("node:timers/promises");
const { autoUpdater } = require("electron-updater");

let backend;
let mainWindow;
let stopping = false;
let mayQuit = false;
// While the Hey Jarvis plugin listens, Jarvis Lite stays in the tray and starts at sign-in.
let background = null;
let tray = null;
const launchedHidden = process.argv.includes("--hidden");

function waitForPort(child, lines) {
  return new Promise((resolve, reject) => {
    // Generous for a slow or busy PC; the folder build normally answers in seconds.
    const timeout = setTimeout(() => finish(new Error("The local service timed out.")), 90_000);

    function finish(error, port) {
      clearTimeout(timeout);
      child.removeListener("error", finish);
      child.removeListener("close", exited);
      lines.removeListener("line", readPort);
      if (error) reject(error);
      else resolve(port);
    }

    function exited() {
      finish(new Error("The local service closed before responding."));
    }

    function readPort(line) {
      const announcement = /^JARVIS_LITE_PORT=(\d{1,5})$/.exec(line);
      if (!announcement) return;
      const port = Number(announcement[1]);
      if (port > 0 && port <= 65535) finish(null, port);
    }

    child.once("error", finish);
    child.once("close", exited);
    lines.on("line", readPort);
  });
}

async function startBackend() {
  // The sidecar is a PyInstaller folder build: the exe sits beside its _internal folder.
  const resourceDir = app.isPackaged ? process.resourcesPath
    : path.join(__dirname, ".build", "sidecar", "jarvis-lite-backend");
  const child = spawn(path.join(resourceDir, "jarvis-lite-backend.exe"), {
    windowsHide: true,
    // Shown in Settings > Copy diagnostics.
    env: { ...process.env, JARVIS_LITE_APP_VERSION: app.getVersion() },
    stdio: ["pipe", "pipe", "pipe"],
  });
  backend = child;
  child.stdin.on("error", () => {});
  child.stderr.on("data", (output) => console.error("Jarvis Lite service:", output.toString().trim()));
  child.on("error", (error) => console.error("Jarvis Lite service:", error.message));
  child.once("close", () => {
    if (backend === child) backend = null;
    if (mainWindow && !stopping) {
      dialog.showErrorBox("Jarvis Lite stopped", "The local service closed. Open Jarvis Lite again to continue.");
      app.quit();
    }
  });

  const lines = readline.createInterface({ input: child.stdout });
  lines.on("line", readAnnouncement);
  const port = await waitForPort(child, lines);
  const origin = `http://127.0.0.1:${port}`;
  const deadline = Date.now() + 10_000;
  while (backend === child && !stopping && Date.now() < deadline) {
    try {
      const response = await fetch(`${origin}/api/status`, {
        signal: AbortSignal.timeout(800),
        redirect: "error",
      });
      if (response.ok && (await response.json()).profile === "lite") return origin;
    } catch {
      // The sidecar may have reserved its socket before loading app state.
    }
    await delay(100);
  }
  throw new Error("The local service did not become ready.");
}

function showWindow() {
  if (!mainWindow || stopping) return;
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.show();
  mainWindow.focus();
}

function setBackground(enabled) {
  background = enabled;
  if (app.isPackaged) app.setLoginItemSettings({ openAtLogin: enabled, args: ["--hidden"] });
  if (enabled && !tray) {
    tray = new Tray(path.join(__dirname, "icon.ico"));
    tray.setToolTip("Jarvis Lite: listening for \"Hey Jarvis\"");
    tray.setContextMenu(Menu.buildFromTemplate([
      { label: "Open Jarvis Lite", click: showWindow },
      { label: "Quit", click: () => app.quit() },
    ]));
    tray.on("click", showWindow);
  } else if (!enabled && tray) {
    tray.destroy();
    tray = null;
  }
  // Without the tray, a hidden window would leave no way back in.
  if (!enabled && mainWindow && !mainWindow.isVisible()) showWindow();
}

function readAnnouncement(line) {
  const setting = /^JARVIS_LITE_BACKGROUND=([01])$/.exec(line);
  if (setting) {
    setBackground(setting[1] === "1");
  } else if (line === "JARVIS_LITE_WAKE" && mainWindow && !stopping) {
    showWindow();
    void mainWindow.webContents.executeJavaScript('window.dispatchEvent(new Event("jarvis-lite-wake"))')
      .catch(() => {});
  }
}

function openExternal(url, allowSource = false) {
  const target = URL.parse(url);
  if (target?.origin === "https://build.nvidia.com" ||
      (allowSource && target?.protocol === "https:" && !target.username && !target.password && !target.port)) {
    void shell.openExternal(target.href).catch(() => {});
  }
}

async function createWindow(origin) {
  const window = new BrowserWindow({
    title: "Jarvis Lite",
    width: 1120,
    height: 820,
    minWidth: 360,
    minHeight: 480,
    autoHideMenuBar: true,
    show: false,
    webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false },
  });
  mainWindow = window;

  function isLocalWindow(contents, requestingOrigin) {
    return contents === window.webContents && requestingOrigin === origin;
  }
  window.webContents.session.setPermissionRequestHandler((contents, permission, grant, details) => {
    const local = isLocalWindow(contents, URL.parse(details.requestingUrl)?.origin);
    const microphone = permission === "media" && details.isMainFrame
      && details.mediaTypes?.length === 1 && details.mediaTypes[0] === "audio";
    grant(local && (permission === "clipboard-sanitized-write" || microphone));
  });
  window.webContents.session.setPermissionCheckHandler((contents, permission, requestingOrigin, details) => {
    const microphone = permission === "media" && details.isMainFrame && details.mediaType === "audio";
    return isLocalWindow(contents, requestingOrigin) && (permission === "clipboard-sanitized-write" || microphone);
  });
  function restrictNavigation(event) {
    if (URL.parse(event.url)?.origin !== origin) {
      event.preventDefault();
      openExternal(event.url);
    }
  }
  window.webContents.on("will-navigate", restrictNavigation);
  window.webContents.on("will-redirect", restrictNavigation);
  window.webContents.setWindowOpenHandler(({ url }) => {
    openExternal(url, true);
    return { action: "deny" };
  });
  window.on("close", (event) => {
    if (mayQuit) return;
    event.preventDefault();
    if (background && !stopping) window.hide();
    else app.quit();
  });
  window.on("closed", () => { mainWindow = null; });
  await window.loadURL(origin);
  if (!stopping && !(launchedHidden && background)) window.show();
}

function askUser(options) {
  // At sign-in the window is hidden in the tray; a parentless dialog still appears.
  const parent = mainWindow?.isVisible() ? mainWindow : undefined;
  return parent ? dialog.showMessageBox(parent, options) : dialog.showMessageBox(options);
}

function configureAutoUpdates() {
  // Packaged builds check the public releases repository in package.json's "publish".
  // Downloading and restarting both wait for the user.
  if (!app.isPackaged) return;
  autoUpdater.autoDownload = false;
  autoUpdater.autoInstallOnAppQuit = false;
  const declined = new Set();
  let busy = false;

  autoUpdater.on("update-available", async (info) => {
    if (busy || declined.has(info.version)) return;
    busy = true;
    const { response } = await askUser({
      type: "info",
      buttons: ["Download update", "Later"],
      defaultId: 0,
      cancelId: 1,
      title: "Jarvis Lite update available",
      message: `Jarvis Lite ${info.version} is available. You have ${app.getVersion()}.`,
      detail: "Download it now? You can keep using Jarvis Lite while it downloads.",
    });
    if (response === 0) {
      autoUpdater.downloadUpdate().catch(updateFailed);
    } else {
      declined.add(info.version);
      busy = false;
    }
  });
  autoUpdater.on("update-downloaded", async (info) => {
    const { response } = await askUser({
      type: "info",
      buttons: ["Restart and update", "Later"],
      defaultId: 0,
      cancelId: 1,
      title: "Jarvis Lite update ready",
      message: `Jarvis Lite ${info.version} has been downloaded.`,
      detail: "Restart now to install it. Your chats and settings are kept. Choose Later to install it the next time you quit.",
    });
    if (response === 0) void installUpdate();
    else autoUpdater.autoInstallOnAppQuit = true;
  });
  function updateFailed(error) {
    // No network or a missing release must never stop Jarvis Lite from working.
    busy = false;
    console.error("Jarvis Lite update:", error?.message ?? error);
  }
  autoUpdater.on("error", updateFailed);
  const check = () => { if (!busy) autoUpdater.checkForUpdates().catch(updateFailed); };
  check();
  // Jarvis Lite can stay in the tray for days, so check again twice a day.
  setInterval(check, 12 * 60 * 60 * 1000).unref();
}

async function installUpdate() {
  if (stopping) return;
  stopping = true;
  // The sidecar holds files the installer replaces, so stop it first.
  await stopBackend();
  mayQuit = true;
  autoUpdater.quitAndInstall(true, true);
}

function waitForExit(child, milliseconds) {
  if (backend !== child) return Promise.resolve(true);
  return new Promise((resolve) => {
    const timeout = setTimeout(() => {
      child.removeListener("close", closed);
      resolve(false);
    }, milliseconds);
    function closed() {
      clearTimeout(timeout);
      resolve(true);
    }
    child.once("close", closed);
  });
}

async function stopBackend() {
  const child = backend;
  if (!child) return;
  child.stdin.end();
  if (await waitForExit(child, 5_000)) return;

  if (child.pid) {
    await new Promise((resolve) => {
      execFile("taskkill", ["/F", "/T", "/PID", String(child.pid)], {
        windowsHide: true,
        timeout: 3_000,
      }, resolve);
    });
  }
  if (!(await waitForExit(child, 1_000))) {
    dialog.showErrorBox("Jarvis Lite is still stopping", "Windows could not close the local service cleanly.");
  }
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", showWindow);
  app.on("before-quit", (event) => {
    if (mayQuit) return;
    event.preventDefault();
    if (stopping) return;
    stopping = true;
    void stopBackend().finally(() => {
      mayQuit = true;
      app.quit();
    });
  });
  app.whenReady().then(async () => {
    try {
      const origin = await startBackend();
      if (!stopping) await createWindow(origin);
      if (!stopping) configureAutoUpdates();
    } catch (error) {
      if (stopping) return;
      dialog.showErrorBox("Could not open Jarvis Lite", error.message);
      app.quit();
    }
  });
}
