"use strict";

const { app, BrowserWindow, Menu, dialog, ipcMain, session, shell } = require("electron");
const { autoUpdater } = require("electron-updater");
const { spawn } = require("node:child_process");
const { randomBytes } = require("node:crypto");
const { mkdirSync, writeFileSync } = require("node:fs");
const path = require("node:path");
const readline = require("node:readline");
const { setTimeout: delay } = require("node:timers/promises");

const smokeDir = process.env.FLOWDESK_WINDOWS_SMOKE_DIR;
let win;
let backend;
let origin;
let shuttingDown = false;
let checking = false;
let updateTimer;
let update = { version: app.getVersion(), status: "unavailable" };
const desktopToken = randomBytes(32).toString("hex");

if (smokeDir) {
  mkdirSync(smokeDir, { recursive: true });
  app.setPath("userData", path.resolve(smokeDir, "profile"));
}

function backendLocation() {
  if (!app.isPackaged) {
    return { python: process.env.FLOWDESK_PYTHON || "python3", script: path.resolve(__dirname, "../app.py") };
  }
  const root = path.join(process.resourcesPath, "backend");
  return {
    python: path.join(root, "python", "python.exe"),
    script: path.join(root, "app", "app.py"),
    ffmpeg: path.join(root, "tools", "ffmpeg.exe"),
    font: path.join(root, "tools", "NotoSansCJKkr-Regular.otf"),
    fontBold: path.join(root, "tools", "NotoSansCJKkr-Bold.otf"),
    narrationModel: path.join(root, "tools", "voice"),
  };
}

function startBackend() {
  const runtime = backendLocation();
  const env = { ...process.env, FLOWDESK_DESKTOP_TOKEN: desktopToken, PYTHONIOENCODING: "utf-8" };
  if (runtime.ffmpeg) env.FLOWDESK_FFMPEG = runtime.ffmpeg;
  if (runtime.font) env.FLOWDESK_VIDEO_FONT = runtime.font;
  if (runtime.fontBold) env.FLOWDESK_VIDEO_FONT_BOLD = runtime.fontBold;
  if (runtime.narrationModel) env.FLOWDESK_NARRATION_MODEL = runtime.narrationModel;
  backend = spawn(runtime.python, ["-u", runtime.script, "--host", "127.0.0.1", "--port", "0", "--data", path.join(app.getPath("userData"), "data")], {
    env, stdio: ["pipe", "pipe", "pipe"], windowsHide: true,
  });

  let stderr = "";
  backend.stderr.setEncoding("utf8");
  backend.stderr.on("data", (text) => { stderr = (stderr + text).slice(-4000); });
  backend.stdin.on("error", () => { /* The process may already be exiting. */ });
  const output = readline.createInterface({ input: backend.stdout });
  let ready = false;
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => reject(new Error("로컬 서비스 응답 시간이 초과됐습니다.")), 30_000);
    backend.once("error", (error) => {
      clearTimeout(timeout);
      reject(error);
    });
    backend.once("exit", (code) => {
      clearTimeout(timeout);
      backend = null;
      if (!ready) reject(new Error(`로컬 서비스 시작에 실패했습니다. (${code})\n${stderr}`));
      else if (!shuttingDown) {
        dialog.showErrorBox("FlowDesk", "로컬 서비스가 종료됐습니다. 앱을 다시 열어 주세요.");
        app.quit();
      }
    });
    output.on("line", (line) => {
      const address = /^FLOWDESK_PORT=(\d+)$/.exec(line);
      if (!address || ready) return;
      ready = true;
      clearTimeout(timeout);
      resolve(`http://127.0.0.1:${Number(address[1])}`);
    });
  });
}

async function stopBackend() {
  const child = backend;
  if (!child) return;
  const exited = new Promise((resolve) => child.once("exit", resolve));
  child.stdin.end();
  await Promise.race([exited, delay(5000, undefined, { ref: false })]);
  if (backend !== child) return;
  if (process.platform === "win32") {
    const taskkill = path.join(process.env.SystemRoot, "System32", "taskkill.exe");
    const stop = spawn(taskkill, ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore", windowsHide: true });
    stop.once("error", () => child.kill());
  } else {
    child.kill();
  }
  await Promise.race([exited, delay(2500, undefined, { ref: false })]);
}

function openDashboard() {
  const original = new URL(origin);
  const privateSession = session.fromPartition("flowdesk-local");
  privateSession.webRequest.onBeforeSendHeaders({ urls: [`${origin}/*`] }, (details, callback) => {
    callback({ requestHeaders: { ...details.requestHeaders, "X-FlowDesk-Desktop": desktopToken } });
  });
  privateSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));

  win = new BrowserWindow({
    width: 1400, height: 920, minWidth: 360, minHeight: 520, show: false,
    backgroundColor: "#111513",
    webPreferences: {
      session: privateSession, preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true, sandbox: true, nodeIntegration: false,
    },
  });
  win.webContents.setWindowOpenHandler(({ url }) => {
    const target = new URL(url);
    const googleAuth = target.origin === "https://accounts.google.com" && target.pathname === "/o/oauth2/v2/auth"
      && /^http:\/\/127\.0\.0\.1:[0-9]+\/flowdesk\/oauth$/.test(target.searchParams.get("redirect_uri") || "");
    if (googleAuth || /^https:\/\/youtu\.be\/[A-Za-z0-9_-]{11}$/.test(url)) void shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (event, target) => {
    if (new URL(event.url || target).origin !== original.origin) event.preventDefault();
  });
  win.once("ready-to-show", () => { if (!smokeDir) win?.show(); });
  win.on("closed", () => { win = null; });
  return win.loadURL(origin);
}

function setUpdate(status, details = {}) {
  update = { version: app.getVersion(), status, ...details };
  if (win && !win.isDestroyed()) win.webContents.send("flowdesk:update-state", update);
}

async function checkForUpdates() {
  if (checking || !app.isPackaged || process.platform !== "win32" || smokeDir ||
      ["downloading", "ready", "restarting"].includes(update.status)) return update;
  checking = true;
  try {
    await autoUpdater.checkForUpdates();
  } catch {
    setUpdate("error");
  } finally {
    checking = false;
  }
  return update;
}

function configureUpdater() {
  if (!app.isPackaged || process.platform !== "win32" || smokeDir) return;
  autoUpdater.autoDownload = true;
  autoUpdater.autoInstallOnAppQuit = true;
  autoUpdater.allowPrerelease = false;
  autoUpdater.allowDowngrade = false;
  autoUpdater.on("checking-for-update", () => setUpdate("checking"));
  autoUpdater.on("update-not-available", () => setUpdate("current"));
  autoUpdater.on("update-available", ({ version }) => setUpdate("downloading", { available: version, percent: 0 }));
  autoUpdater.on("download-progress", ({ percent }) => setUpdate("downloading", { available: update.available, percent: Math.round(percent) }));
  autoUpdater.on("update-downloaded", ({ version }) => setUpdate("ready", { available: version }));
  autoUpdater.on("error", () => setUpdate("error"));
  setUpdate("idle");
  setTimeout(() => void checkForUpdates(), 2000).unref();
  updateTimer = setInterval(() => void checkForUpdates(), 4 * 60 * 60 * 1000);
  updateTimer.unref();
}

function requestIsLocal(event) {
  return Boolean(win && event.sender === win.webContents && event.senderFrame?.url.startsWith(`${origin}/`));
}

ipcMain.handle("flowdesk:update", async (event, action) => {
  if (!requestIsLocal(event)) return null;
  if (action === "check") return checkForUpdates();
  if (action === "apply" && update.status === "ready" && !shuttingDown) {
    shuttingDown = true;
    setUpdate("restarting");
    await stopBackend();
    autoUpdater.quitAndInstall(false, true);
  }
  return update;
});

async function smokeTest() {
  async function api(route, payload) {
    const headers = { "X-FlowDesk-Desktop": desktopToken };
    const options = { headers };
    if (payload !== undefined) {
      options.method = "POST";
      headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(payload);
    }
    const response = await fetch(origin + route, options);
    if (!response.ok) throw new Error(`${route} returned ${response.status}`);
    return response.json();
  }

  const title = "Windows 실행 확인";
  const draft = await api("/api/videos", { topic: title, format: "short", notes: "자막과 내레이션을 확인합니다." });
  await api(`/api/videos/${draft.id}/render`, {});
  let state;
  const deadline = Date.now() + 120_000;
  while (Date.now() < deadline) {
    state = await api("/api/state");
    const video = state.videos.find(({ id }) => id === draft.id);
    if (video.status === "ready") break;
    if (video.error) throw new Error(video.error);
    await delay(750);
  }
  const video = state?.videos.find(({ id }) => id === draft.id);
  if (video?.status !== "ready") throw new Error("MP4 render timed out");
  const render = video.renderInfo;
  if (render?.width !== 1080 || render.height !== 1920 || render.fps !== 30 || !render.narration) {
    throw new Error("1080p Shorts or Korean narration missing");
  }
  const dashboard = await win.webContents.executeJavaScript("document.querySelector('h1')?.textContent");
  if (dashboard !== "자동화 대시보드" || state.portfolio.symbol !== "DEMO") {
    throw new Error("Dashboard or sample portfolio missing");
  }
  const shortsPanel = await win.webContents.executeJavaScript(`new Promise((resolve) => {
    location.hash = "youtube";
    setTimeout(() => resolve(Boolean(document.querySelector(".shorts-panel"))), 600);
  })`);
  if (!shortsPanel || state.shorts.enabled || state.shorts.times.length !== 2) {
    throw new Error("Shorts controls or default schedule missing");
  }
  writeFileSync(path.join(smokeDir, "result.json"), JSON.stringify({ ok: true, version: app.getVersion(), dashboard, video: video.status, render }));
}

if (app.requestSingleInstanceLock()) {
  app.on("second-instance", () => {
    if (win?.isMinimized()) win.restore();
    win?.show();
    win?.focus();
  });

  app.whenReady().then(async () => {
    Menu.setApplicationMenu(null);
    origin = await startBackend();
    await openDashboard();
    configureUpdater();
    if (smokeDir) {
      await smokeTest();
      app.quit();
    }
  }).catch((error) => {
    if (smokeDir) writeFileSync(path.join(smokeDir, "result.json"), JSON.stringify({ ok: false, error: error.message }));
    else dialog.showErrorBox("FlowDesk 시작 오류", error.message);
    app.quit();
  });
} else {
  app.quit();
}

app.on("window-all-closed", () => app.quit());
app.on("before-quit", (event) => {
  if (updateTimer) clearInterval(updateTimer);
  if (!backend || shuttingDown) return;
  event.preventDefault();
  shuttingDown = true;
  void stopBackend().finally(() => app.quit());
});
