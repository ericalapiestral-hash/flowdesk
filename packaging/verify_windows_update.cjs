"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const { extractFile } = require("@electron/asar");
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
    return JSON.parse(extractFile(asar, "package.json")).version;
  } catch {
    return null; // NSIS may still be replacing the installed files.
  }
}

async function test() {
  assert.ok(fs.existsSync(binary), "0.0.9 was not installed");
  assert.equal(installedVersion(), "0.0.9");
  let app = await electron.launch({ executablePath: binary, args: [], timeout: 30000 });
  try {
    let page = await app.firstWindow({ timeout: 30000 });
    await page.getByRole("heading", { name: "자동화 대시보드" }).waitFor();
    assert.equal(await app.evaluate(({ app }) => app.getVersion()), "0.0.9");
    await page.getByRole("link", { name: "설정", exact: true }).click();
    const field = page.getByLabel("예약 주제");
    await field.fill(marker);
    await page.getByRole("button", { name: "설정 저장" }).click();
    await page.getByText("예약 설정을 저장했습니다.", { exact: true }).waitFor();
    await page.getByRole("button", { name: "재시작 후 설치" }).waitFor({ timeout: 240000 });
    const downloaded = await page.evaluate(() => window.flowdeskDesktop.updateState());
    assert.equal(downloaded.status, "ready");
    assert.equal(downloaded.available, "0.1.0");
    console.log("0.0.9 automatically found and downloaded v0.1.0 from GitHub Releases");

    await app.close();
    app = null;
    await waitFor(() => installedVersion() === "0.1.0", 150000, "Closing 0.0.9 did not install 0.1.0");
    await delay(4000);
    app = await electron.launch({ executablePath: binary, args: [], timeout: 30000 });
    page = await app.firstWindow({ timeout: 30000 });
    await page.getByRole("heading", { name: "자동화 대시보드" }).waitFor();
    assert.equal(await app.evaluate(({ app }) => app.getVersion()), "0.1.0");
    await page.getByRole("link", { name: "설정", exact: true }).click();
    assert.equal(await page.getByLabel("예약 주제").inputValue(), marker);
    console.log("Closing FlowDesk installed v0.1.0. The installed app relaunched and retained its settings.");
  } finally {
    await app?.close();
  }
}

test().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
