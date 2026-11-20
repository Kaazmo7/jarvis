const { app, BrowserWindow, Tray, Menu, Notification, dialog } = require("electron");
const { autoUpdater } = require("electron-updater");
const { execFile, spawn } = require("child_process");
const path = require("path");
const http = require("http");
const fs = require("fs");

const STATIC_PORT = 3000;
const BACKEND_PORT = 8000;

let backendProcess;
let staticServer;
let tray;
let mainWindow;
let isQuitting = false;
let exitIntent = null;

function configureAutoUpdates() {
  // Development runs have no update metadata and must never contact GitHub.
  // Packaged builds use electron-builder's GitHub provider configured in
  // package.json. Downloads and installation both remain opt-in so an update
  // cannot interrupt a voice session or discard in-progress work.
  if (!app.isPackaged) return;

  autoUpdater.autoDownload = false;
  autoUpdater.autoInstallOnAppQuit = false;

  autoUpdater.on("update-available", async (info) => {
    const { response } = await dialog.showMessageBox(mainWindow, {
      type: "info",
      buttons: ["Download update", "Later"],
      defaultId: 0,
      cancelId: 1,
      title: "Jarvis update available",
      message: `Jarvis ${info.version} is available.`,
      detail: "Download it now? You can keep using Jarvis while it downloads.",
    });
    if (response === 0) autoUpdater.downloadUpdate().catch(reportUpdateError);
  });

  autoUpdater.on("update-downloaded", async (info) => {
    const { response } = await dialog.showMessageBox(mainWindow, {
      type: "info",
      buttons: ["Restart and install", "Later"],
      defaultId: 0,
      cancelId: 1,
      title: "Jarvis update ready",
      message: `Jarvis ${info.version} has been downloaded.`,
      detail: "Restart now to install the update. Choosing Later keeps the current version running.",
    });
    if (response === 0) await requestExit("update");
  });

  autoUpdater.on("error", reportUpdateError);
  autoUpdater.checkForUpdates().catch(reportUpdateError);
}

function reportUpdateError(error) {
  // An unavailable network or a private GitHub release should never prevent
  // Jarvis itself from launching. Detailed diagnostics stay in the main log.
  console.warn("Update failed:", error?.message || error);
  if (exitIntent === "update" && isQuitting) {
    isQuitting = false;
    exitIntent = null;
    spawnBackend();
    dialog.showErrorBox("Jarvis update failed", "Jarvis could not install the update. You can continue using the current version.");
  }
}

function spawnBackend() {
  // Milestone AT — launch the supervisor (--supervise), not the backend directly.
  // The supervisor owns the backend's lifecycle and health-restarts it, so a
  // crash or wedge self-heals and Electron is no longer the backend's owner.
  if (app.isPackaged) {
    const exeName = process.platform === "win32" ? "jarvis-backend.exe" : "jarvis-backend";
    const exePath = path.join(process.resourcesPath, "backend", exeName);
    backendProcess = spawn(exePath, ["--supervise"]);
  } else {
    const backendDir = path.join(__dirname, "..", "backend");
    backendProcess = spawn(
      path.join(backendDir, ".venv", "Scripts", "python.exe"),
      ["run_packaged.py", "--supervise"],
      { cwd: backendDir }
    );
  }
  backendProcess.stdout.on("data", (d) => console.log(`[backend] ${d}`));
  backendProcess.stderr.on("data", (d) => console.error(`[backend] ${d}`));
  const child = backendProcess;
  child.on("error", (error) => console.error("Could not start the Jarvis backend:", error));
  child.once("close", () => {
    if (backendProcess === child) backendProcess = null;
  });
}

const MIME_TYPES = {
  ".html": "text/html",
  ".js": "text/javascript",
  ".css": "text/css",
  ".json": "application/json",
  ".ico": "image/x-icon",
  ".svg": "image/svg+xml",
  ".txt": "text/plain",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
};

function serveStaticFrontend() {
  const outDir = app.isPackaged
    ? path.join(process.resourcesPath, "out")
    : path.join(__dirname, "..", "frontend", "out");

  staticServer = http.createServer((req, res) => {
    let urlPath = req.url.split("?")[0];
    if (urlPath === "/") urlPath = "/index.html";
    let filePath = path.join(outDir, urlPath);

    if (!fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
      if (fs.existsSync(`${filePath}.html`)) {
        filePath = `${filePath}.html`;
      } else {
        filePath = path.join(outDir, "404.html");
        res.statusCode = 404;
      }
    }

    res.setHeader("Content-Type", MIME_TYPES[path.extname(filePath)] || "application/octet-stream");
    fs.createReadStream(filePath).pipe(res);
  });

  staticServer.listen(STATIC_PORT, "127.0.0.1");
}

function waitForBackend(maxWaitMs = 30000) {
  const deadline = Date.now() + maxWaitMs;
  return new Promise((resolve, reject) => {
    const tryOnce = () => {
      http
        .get(`http://127.0.0.1:${BACKEND_PORT}/health`, (res) => {
          if (res.statusCode === 200) resolve();
          else retry();
        })
        .on("error", retry);
    };
    const retry = () => {
      if (Date.now() > deadline) {
        reject(new Error("Backend did not become healthy in time"));
        return;
      }
      setTimeout(tryOnce, 500);
    };
    tryOnce();
  });
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1100,
    height: 850,
  });

  mainWindow.on("close", (event) => {
    if (isQuitting) return;
    event.preventDefault();
    mainWindow.hide();
    showTrayNoticeOnce();
  });

  // Use "localhost", not "127.0.0.1" — the backend's CORS_ORIGINS allowlist is
  // origin-exact, and the two are different origins to the browser.
  mainWindow.loadURL(`http://localhost:${STATIC_PORT}/`);
}

function getIconPath() {
  return app.isPackaged
    ? path.join(process.resourcesPath, "favicon.ico")
    : path.join(__dirname, "..", "frontend", "out", "favicon.ico");
}

function openWindow() {
  mainWindow?.show();
  mainWindow?.focus();
}

function createTray() {
  tray = new Tray(getIconPath());
  tray.setToolTip("Jarvis");
  tray.setContextMenu(
    Menu.buildFromTemplate([
      {
        label: "Open Jarvis",
        click: openWindow,
      },
      {
        label: "Quit Jarvis",
        click: () => app.quit(),
      },
    ])
  );
  tray.on("click", openWindow);
}

function showTrayNoticeOnce() {
  const markerPath = path.join(app.getPath("userData"), "tray-notice-shown");
  if (fs.existsSync(markerPath)) return;

  new Notification({
    title: "Jarvis",
    body: "Jarvis is still running in the tray.",
  }).show();

  try {
    fs.writeFileSync(markerPath, "");
  } catch (err) {
    console.error("Failed to write tray notice marker:", err);
  }
}

app.whenReady().then(async () => {
  app.setLoginItemSettings({ openAtLogin: true });
  createTray();
  spawnBackend();
  serveStaticFrontend();
  try {
    await waitForBackend();
  } catch (err) {
    console.error(err);
  }
  if (isQuitting) return;
  createWindow();
  configureAutoUpdates();
});

function stopBackend() {
  const child = backendProcess;
  if (!child?.pid) return Promise.resolve();

  return new Promise((resolve, reject) => {
    // Windows taskkill must finish the whole tree. On POSIX the supervisor
    // stops its worker on SIGTERM, and its close confirms that cleanup ended.
    const windows = process.platform === "win32";
    let treeStopped = !windows;
    const timeout = setTimeout(() => finish(new Error("The backend did not stop in time.")), 25_000);

    function finish(error) {
      clearTimeout(timeout);
      child.removeListener("close", onClose);
      if (error) reject(error);
      else resolve();
    }

    function onClose() {
      if (treeStopped) finish();
    }

    child.once("close", onClose);
    if (windows) {
      execFile("taskkill", ["/F", "/T", "/PID", String(child.pid)], {
        windowsHide: true,
        timeout: 20_000,
      }, (error) => {
        if (error) {
          finish(error);
          return;
        }
        treeStopped = true;
        if (backendProcess !== child) finish();
      });
    } else if (!child.kill("SIGTERM") && child.exitCode === null && child.signalCode === null) {
      finish(new Error("Could not signal the backend to stop."));
    }
  });
}

async function requestExit(intent) {
  if (exitIntent) return;
  exitIntent = intent;
  try {
    await stopBackend();
    isQuitting = true;
    if (intent === "update") autoUpdater.quitAndInstall();
    else app.quit();
  } catch (error) {
    if (isQuitting && intent === "update") {
      reportUpdateError(error);
      return;
    }
    isQuitting = false;
    exitIntent = null;
    console.error("Jarvis shutdown failed:", error);
    dialog.showErrorBox("Jarvis is still running", "The backend could not be stopped. Try quitting again.");
  }
}

app.on("before-quit", (event) => {
  if (isQuitting) return;
  event.preventDefault();
  void requestExit("quit");
});

app.on("will-quit", () => {
  if (staticServer) staticServer.close();
});
