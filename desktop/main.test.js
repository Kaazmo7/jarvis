const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const mainSource = fs.readFileSync(path.join(__dirname, "main.js"), "utf8");
const nextTick = () => new Promise((resolve) => setImmediate(resolve));

async function launch({ waitForHealth = false } = {}) {
  const app = Object.assign(new EventEmitter(), { isPackaged: true, whenReady: () => Promise.resolve() });
  const updater = new EventEmitter();
  const backend = Object.assign(new EventEmitter(), {
    pid: 123,
    stdout: new EventEmitter(),
    stderr: new EventEmitter(),
  });
  let window;
  let quitMenu;
  let finishTreeKill;
  let finishHealth;
  let closeServerCount = 0;
  let installerCalls = 0;
  let quitCount = 0;
  const errors = [];

  function cancelableEvent() {
    return { canceled: false, preventDefault() { this.canceled = true; } };
  }

  function closeWindow() {
    const event = cancelableEvent();
    window.emit("close", event);
    return event.canceled;
  }

  app.quit = () => {
    const event = cancelableEvent();
    app.emit("before-quit", event);
    if (!event.canceled && !closeWindow()) {
      quitCount += 1;
      app.emit("will-quit");
    }
  };
  updater.checkForUpdates = () => Promise.resolve();
  updater.quitAndInstall = () => {
    installerCalls += 1;
    if (!closeWindow()) {
      quitCount += 1;
      app.emit("will-quit");
    }
  };

  function BrowserWindow() {
    window = Object.assign(new EventEmitter(), { loadURL() {}, hide() {} });
    return window;
  }
  class Tray {
    setToolTip() {}
    setContextMenu(items) { quitMenu = items.find((item) => item.label === "Quit Jarvis"); }
    on() {}
  }
  app.setLoginItemSettings = () => {};
  app.getPath = () => "C:/Jarvis test";

  vm.runInNewContext(mainSource, {
    __dirname,
    process: { platform: "win32", resourcesPath: "C:/Jarvis" },
    console: { log() {}, warn() {}, error() {} },
    setTimeout,
    clearTimeout,
    require(name) {
      if (name === "electron") return {
        app, BrowserWindow, Tray, Menu: { buildFromTemplate: (items) => items },
        dialog: { showMessageBox: async () => ({ response: 0 }), showErrorBox: (title) => errors.push(title) },
      };
      if (name === "electron-updater") return { autoUpdater: updater };
      if (name === "child_process") return {
        spawn: () => backend,
        execFile: (executable, args, _options, done) => {
          assert.equal(executable, "taskkill");
          assert.deepEqual([...args], ["/F", "/T", "/PID", "123"]);
          finishTreeKill = done;
        },
      };
      if (name === "http") return {
        createServer: () => ({ listen() {}, close() { closeServerCount += 1; } }),
        get: (_url, onResponse) => {
          finishHealth = () => queueMicrotask(() => onResponse({ statusCode: 200 }));
          if (!waitForHealth) finishHealth();
          return { on() {} };
        },
      };
      if (name === "fs") return { existsSync: () => true };
      if (name === "path") return path;
      throw new Error("Unexpected module " + name);
    },
  });
  await nextTick();
  return {
    closeWindow, quitFromTray: () => quitMenu.click(), acceptUpdate: () => updater.emit("update-downloaded", { version: "next" }),
    finishTreeKill: (error) => finishTreeKill(error), closeBackend: () => backend.emit("close"),
    finishHealth: () => finishHealth(),
    get hasWindow() { return !!window; },
    get quitCount() { return quitCount; },
    get installerCalls() { return installerCalls; },
    get closeServerCount() { return closeServerCount; },
    errors,
  };
}

test("tray Quit waits for the supervisor and Windows process tree", async () => {
  const jarvis = await launch();
  assert.equal(jarvis.closeWindow(), true);
  jarvis.quitFromTray();
  jarvis.closeBackend();
  await nextTick();
  assert.equal(jarvis.quitCount, 0);
  jarvis.finishTreeKill(null);
  await nextTick();
  assert.equal(jarvis.quitCount, 1);
  assert.equal(jarvis.closeServerCount, 1);
});

test("Restart and Install waits for cleanup and allows the window to close", async () => {
  const jarvis = await launch();
  jarvis.acceptUpdate();
  await nextTick();
  assert.equal(jarvis.installerCalls, 0);
  jarvis.finishTreeKill(null);
  jarvis.closeBackend();
  await nextTick();
  assert.equal(jarvis.installerCalls, 1);
  assert.equal(jarvis.quitCount, 1);
});

test("a failed shutdown leaves the UI open and allows a later retry", async () => {
  const jarvis = await launch();
  jarvis.quitFromTray();
  jarvis.finishTreeKill(new Error("taskkill failed"));
  await nextTick();
  assert.equal(jarvis.quitCount, 0);
  assert.equal(jarvis.errors.length, 1);
  jarvis.quitFromTray();
  jarvis.closeBackend();
  jarvis.finishTreeKill(null);
  await nextTick();
  assert.equal(jarvis.quitCount, 1);
});


test("an early failed quit still leaves a window available", async () => {
  const jarvis = await launch({ waitForHealth: true });
  assert.equal(jarvis.hasWindow, false);
  jarvis.quitFromTray();
  jarvis.finishHealth();
  await nextTick();
  jarvis.finishTreeKill(new Error("taskkill failed"));
  await nextTick();
  assert.equal(jarvis.hasWindow, true);
  assert.equal(jarvis.quitCount, 0);
});
