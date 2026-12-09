"use strict";

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("flowdeskDesktop", {
  updateState: () => ipcRenderer.invoke("flowdesk:update", "status"),
  checkForUpdates: () => ipcRenderer.invoke("flowdesk:update", "check"),
  applyUpdate: () => ipcRenderer.invoke("flowdesk:update", "apply"),
  onUpdateState: (callback) => {
    ipcRenderer.on("flowdesk:update-state", (_event, state) => callback(state));
  },
});
