import { contextBridge, ipcRenderer } from 'electron';
import type { DeskAPI } from './contracts';

const desk: DeskAPI = {
  snapshot: () => ipcRenderer.invoke('desk:snapshot'),
  command: (type, runId, expectedRevision) => ipcRenderer.invoke('desk:command', type, runId, expectedRevision),
  replay: (runId, after) => ipcRenderer.invoke('desk:replay', runId, after),
};

contextBridge.exposeInMainWorld('desk', Object.freeze(desk));
