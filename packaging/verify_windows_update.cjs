"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const { spawnSync } = require("node:child_process");
const path = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const { extractFile, uncache } = require("@electron/asar");
const { _electron: electron } = require("playwright");

const binary = path.join(process.env.LOCALAPPDATA, "Programs", "FlowDesk", "FlowDesk.exe");
const asar = path.join(path.dirname(binary), "resources", "app.asar");
const marker = "업데이트 저장 확인";

async function waitFor(check, timeout, description) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    if (await check()) return;
    await delay(750);
  }
  throw new Error(description);
}

function installedVersion() {
  try {
    uncache(asar);
    return JSON.parse(extractFile(asar, "package.json")).version;
  } catch {
    return null; // NSIS may still be replacing the installed files.
  }
}

async function test() {
  assert.ok(fs.existsSync(binary), "0.2.0 was not installed");
  assert.equal(installedVersion(), "0.2.0");
  const appData = path.join(process.env.APPDATA, "FlowDesk", "data");
  fs.mkdirSync(appData, { recursive: true });
  const python = path.join(path.dirname(binary), "resources", "backend", "python", "python.exe");
  const seed = spawnSync(python, ["-c",
    "import sys; from pathlib import Path; from secrets_store import SecretStore; " +
    "SecretStore(Path(sys.argv[1])).set('youtube', {'client_id': 'stub.apps.googleusercontent.com', " +
    "'client_secret': 'test-only', 'refresh_token': 'test-only', " +
    "'channel': {'id': 'UC' + 's' * 22, 'title': 'Update fixture channel', 'handle': '@upgradefixture'}})",
    appData], { encoding: "utf8" });
  assert.equal(seed.status, 0, seed.stderr);
  async function launch() {
    const running = await electron.launch({ executablePath: binary, args: [], timeout: 30000 });
    for (const stream of [running.process().stdout, running.process().stderr]) {
      stream?.on("data", (chunk) => {
        process.stdout.write(String(chunk).replace(/(https?:\/\/[^\s?"']+)\?[^\s"']+/g, "$1?[redacted]"));
      });
    }
    return running;
  }

  let app = await launch();
  try {
    let page = await app.firstWindow({ timeout: 30000 });
    page.setDefaultTimeout(25000);
    await page.getByRole("heading", { name: "자동화 대시보드" }).waitFor();
    assert.equal(await app.evaluate(({ app }) => app.getVersion()), "0.2.0");
    await page.getByRole("link", { name: "설정", exact: true }).click();
    const field = page.getByLabel("예약 주제");
    await field.fill(marker);
    await page.getByRole("button", { name: "설정 저장" }).click();
    await page.getByText("예약 설정을 저장했습니다.", { exact: true }).waitFor();
    console.log("v0.2.0 launched and saved the migration marker");
    let last = "";
    await waitFor(async () => {
      const update = await page.evaluate(() => window.flowdeskDesktop.updateState());
      const snapshot = JSON.stringify(update);
      if (snapshot !== last) {
        console.log("Updater state", snapshot);
        last = snapshot;
      }
      if (update.status === "error") throw new Error("The updater reported an error");
      return update.status === "ready";
    }, 240000, "The automatic update did not download");
    const downloaded = await page.evaluate(() => window.flowdeskDesktop.updateState());
    assert.equal(downloaded.status, "ready");
    assert.equal(downloaded.available, "0.3.0");
    console.log("0.2.0 automatically found and downloaded v0.3.0 from GitHub Releases");

    await app.evaluate(({ app }) => app.on("quit", (_event, code) => console.log("Normal exit code", code)));
    const closed = app.waitForEvent("close", { timeout: 45000 });
    await app.evaluate(({ BrowserWindow }) => {
      setTimeout(() => BrowserWindow.getAllWindows().forEach((window) => window.close()), 50);
    });
    await closed;
    app = null;
    console.log("The 0.2.0 main window exited. Verifying the installed installer payload.");
    await waitFor(() => installedVersion() === "0.3.0", 90000, "Closing 0.2.0 did not install 0.3.0");
    await delay(4000);
    app = await launch();
    page = await app.firstWindow({ timeout: 30000 });
    page.setDefaultTimeout(25000);
    await page.getByRole("heading", { name: "자동화 대시보드" }).waitFor();
    assert.equal(await app.evaluate(({ app }) => app.getVersion()), "0.3.0");
    await page.getByRole("link", { name: "설정", exact: true }).click();
    assert.equal(await page.getByLabel("예약 주제").inputValue(), marker);
    await page.getByRole("link", { name: "주식 자동화", exact: true }).click();
    await page.getByRole("heading", { name: "KIS 실시간 시세와 자동매매" }).waitFor();
    assert.ok(await page.getByRole("button", { name: "자동매매 시작" }).isDisabled());
    await page.getByRole("link", { name: "유튜브 스튜디오", exact: true }).click();
    await page.getByText("Update fixture channel", { exact: true }).waitFor();
    await page.getByRole("heading", { name: "쇼츠 자동화" }).waitFor();
    assert.equal(await page.getByLabel("쇼츠 명령창").count(), 1);
    assert.equal(await page.getByLabel("하루 쇼츠 두 편 자동 예약").isChecked(), false);
    assert.equal(await page.getByLabel("첫 공개 시간").inputValue(), "12:00");
    assert.equal(await page.getByLabel("두 번째 공개 시간").inputValue(), "19:00");
    console.log("Closing FlowDesk installed v0.3.0. The updated app retained its settings and encrypted channel connection and exposed the Shorts controls.");
  } finally {
    await app?.close();
  }
}

test().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
