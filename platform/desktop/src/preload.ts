import { contextBridge, ipcRenderer } from 'electron';
import type { DeskAPI } from './contracts';

const desk: DeskAPI = {
  snapshot: () => ipcRenderer.invoke('desk:snapshot'),
  command: (type, runId, expectedRevision) => ipcRenderer.invoke('desk:command', type, runId, expectedRevision),
  replay: (runId, after) => ipcRenderer.invoke('desk:replay', runId, after),
  runtimes: () => ipcRenderer.invoke('desk:runtimes'),
  runtime: (action, provider) => ipcRenderer.invoke('desk:runtime', action, provider),
};

contextBridge.exposeInMainWorld('desk', Object.freeze(desk));
