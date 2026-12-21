import { contextBridge, ipcRenderer } from 'electron';
import type { DeskAPI } from './contracts';

const desk: DeskAPI = {
  snapshot: () => ipcRenderer.invoke('desk:snapshot'),
  command: (type, runId, expectedRevision) => ipcRenderer.invoke('desk:command', type, runId, expectedRevision),
  replay: (runId, after) => ipcRenderer.invoke('desk:replay', runId, after),
  runtimes: () => ipcRenderer.invoke('desk:runtimes'),
  runtime: (action, provider) => ipcRenderer.invoke('desk:runtime', action, provider),
  store: () => ipcRenderer.invoke('desk:store'),
  storeAction: (action, name) => (name === undefined ? ipcRenderer.invoke('desk:storeAction', action) : ipcRenderer.invoke('desk:storeAction', action, name)),
  calendar: () => ipcRenderer.invoke('desk:calendar'),
  calendarAction: (action) => ipcRenderer.invoke('desk:calendarAction', action),
  drive: () => ipcRenderer.invoke('desk:drive'),
  driveAction: (action, arg) => (arg === undefined ? ipcRenderer.invoke('desk:driveAction', action) : ipcRenderer.invoke('desk:driveAction', action, arg)),
  api: () => ipcRenderer.invoke('desk:api'),
  apiAction: (action, arg) => (arg === undefined ? ipcRenderer.invoke('desk:apiAction', action) : ipcRenderer.invoke('desk:apiAction', action, arg)),
  phone: () => ipcRenderer.invoke('desk:phone'),
  phoneAction: (action, arg) => (arg === undefined ? ipcRenderer.invoke('desk:phoneAction', action) : ipcRenderer.invoke('desk:phoneAction', action, arg)),
  drafts: () => ipcRenderer.invoke('desk:drafts'),
  draftLog: () => ipcRenderer.invoke('desk:draftLog'),
  draftsAction: (action, arg) => (arg === undefined ? ipcRenderer.invoke('desk:draftsAction', action) : ipcRenderer.invoke('desk:draftsAction', action, arg)),
  gmail: () => ipcRenderer.invoke('desk:gmail'),
  gmailAction: (action) => ipcRenderer.invoke('desk:gmailAction', action),
  practiceHistory: () => ipcRenderer.invoke('desk:practiceHistory'),
  practiceState: () => ipcRenderer.invoke('desk:practiceState'),
  practice: (action, revision, fingerprint) => (fingerprint === undefined
    ? ipcRenderer.invoke('desk:practice', action, revision)
    : ipcRenderer.invoke('desk:practice', action, revision, fingerprint)),
};

contextBridge.exposeInMainWorld('desk', Object.freeze(desk));
