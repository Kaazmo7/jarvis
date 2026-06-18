const { app, BrowserWindow } = require("electron");
const { spawn } = require("child_process");
const path = require("path");
const http = require("http");
const fs = require("fs");

const STATIC_PORT = 3000;
const BACKEND_PORT = 8000;

let backendProcess;
let staticServer;

function spawnBackend() {
  if (app.isPackaged) {
    const exePath = path.join(process.resourcesPath, "jarvis-backend.exe");
    backendProcess = spawn(exePath);
  } else {
    const backendDir = path.join(__dirname, "..", "backend");
    backendProcess = spawn(
      path.join(backendDir, ".venv", "Scripts", "python.exe"),
      ["run_packaged.py"],
      { cwd: backendDir }
    );
  }
  backendProcess.stdout.on("data", (d) => console.log(`[backend] ${d}`));
  backendProcess.stderr.on("data", (d) => console.error(`[backend] ${d}`));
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
  const win = new BrowserWindow({
    width: 1100,
    height: 850,
  });
  // Use "localhost", not "127.0.0.1" — the backend's CORS_ORIGINS allowlist is
  // origin-exact, and the two are different origins to the browser.
  win.loadURL(`http://localhost:${STATIC_PORT}/`);
}

app.whenReady().then(async () => {
  spawnBackend();
  serveStaticFrontend();
  try {
    await waitForBackend();
  } catch (err) {
    console.error(err);
  }
  createWindow();
});

app.on("window-all-closed", () => {
  if (backendProcess) backendProcess.kill();
  if (staticServer) staticServer.close();
  app.quit();
});
