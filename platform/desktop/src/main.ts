import { app, BrowserWindow, dialog, ipcMain, powerMonitor, session, shell, type IpcMainInvokeEvent } from 'electron';
import { mkdirSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import type { ApiAction, CalendarAction, CommandType, DraftInput, DraftsAction, PhoneAction, DriveAction, GmailAction, PracticeAction, Provider, RuntimeAction, StoreAction } from './contracts';
import { MemoryVault } from './gmail';
import { Host } from './host';
import { SafeStorageVault } from './vault';

const COMMANDS: ReadonlySet<string> = new Set<CommandType>(['run.start', 'run.pause', 'run.resume', 'run.cancel', 'run.advance']);
const RUNTIME_ACTIONS: ReadonlySet<string> = new Set<RuntimeAction>(['refresh', 'disconnect', 'check']);
const PROVIDERS: ReadonlySet<string> = new Set<Provider>(['codex', 'claude']);
const PRACTICE_ACTIONS: ReadonlySet<string> = new Set<PracticeAction>(['start', 'advance', 'approve', 'skip', 'take', 'handback', 'close']);
const FINGERPRINT = /^[0-9a-f]{64}$/i;
const BACKUP_NAME = /^desk-(daily|manual|pre-update)-v[0-9]{1,3}-[0-9]{8}T[0-9]{12}Z\.sqlite3$/;
const CALENDAR_ACTIONS: ReadonlySet<string> = new Set<CalendarAction>(['connect', 'cancel', 'read', 'disconnect', 'revoke']);
const DRAFTS_PLAIN: ReadonlySet<string> = new Set<DraftsAction>(['connect', 'cancel', 'discard', 'disconnect', 'revoke']);
const SHA256 = /^[0-9a-f]{64}$/;
const PHONE_PLAIN: ReadonlySet<string> = new Set<PhoneAction>(['start', 'stop', 'code', 'reset']);
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const DRIVE_ID = /^[A-Za-z0-9_-]{10,128}$/;
const DRIVE_PLAIN: ReadonlySet<string> = new Set<DriveAction>(['connect', 'cancel', 'list', 'disconnect', 'revoke']);
const GMAIL_ACTIONS: ReadonlySet<string> = new Set<GmailAction>(['connect', 'cancel', 'read', 'disconnect', 'revoke']);
const indexPath = join(__dirname, 'index.html');
const indexUrl = pathToFileURL(indexPath).href;
/** The index page, optionally on one of its own screens (#today, #live...): same document, no navigation. */
const isIndex = (url: string) => url === indexUrl || (url.startsWith(`${indexUrl}#`) && /^#[a-z]{1,20}$/.test(url.slice(indexUrl.length)));

let window: BrowserWindow | null = null;
let host: Host | null = null;

// Set before the single-instance lock so a temporary smoke-test profile
// neither collides with nor writes into the real one.
if (process.env.DESK_DATA_DIR) {
  const dataDir = resolve(process.env.DESK_DATA_DIR);
  mkdirSync(dataDir, { recursive: true });
  app.setPath('userData', dataDir);
}

function isRunId(value: unknown): value is string {
  return typeof value === 'string' && value.length > 0 && value.length <= 128;
}

function isCount(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;
}

/** Only short identifier-like codes cross to the renderer, never messages or paths. */
function safeCode(error: unknown): string {
  const { code, message } = (error ?? {}) as { code?: unknown; message?: unknown };
  for (const candidate of [code, message]) {
    if (typeof candidate === 'string' && /^[A-Za-z][A-Za-z0-9_]{0,48}$/.test(candidate)) return candidate;
  }
  return 'HOST_ERROR';
}

function handle(channel: string, action: (host: Host, args: unknown[]) => unknown): void {
  ipcMain.handle(channel, async (event: IpcMainInvokeEvent, ...args: unknown[]) => {
    const contents = window?.webContents;
    const frame = event.senderFrame;
    if (!contents || event.sender !== contents || !frame || frame !== contents.mainFrame || !isIndex(frame.url)) {
      throw new Error('DESK:FORBIDDEN');
    }
    if (!host) throw new Error('DESK:HOST_UNAVAILABLE');
    try {
      // Awaited here so asynchronous rejections are sanitized too.
      return await action(host, args);
    } catch (error) {
      throw new Error(`DESK:${safeCode(error)}`);
    }
  });
}

function invalid(): never {
  throw Object.assign(new Error('INVALID_REQUEST'), { code: 'INVALID_REQUEST' });
}

function registerIpc(): void {
  handle('desk:snapshot', (desk, args) => (args.length === 0 ? desk.snapshot() : invalid()));
  handle('desk:command', (desk, args) => {
    const [type, runId, revision] = args;
    if (args.length !== 3 || typeof type !== 'string' || !COMMANDS.has(type)) invalid();
    if (!(runId === null || isRunId(runId)) || !isCount(revision)) invalid();
    return desk.command(type as CommandType, runId, revision);
  });
  handle('desk:replay', (desk, args) => {
    const [runId, after] = args;
    if (args.length !== 2 || !isRunId(runId) || !isCount(after)) invalid();
    return desk.replay(runId, after);
  });
  handle('desk:runtimes', (desk, args) => (args.length === 0 ? desk.runtimes() : invalid()));
  handle('desk:runtime', (desk, args) => {
    const [action, provider] = args;
    if (args.length !== 2 || typeof action !== 'string' || !RUNTIME_ACTIONS.has(action)) invalid();
    if (typeof provider !== 'string' || !PROVIDERS.has(provider)) invalid();
    return desk.runtime(action as RuntimeAction, provider as Provider);
  });
  handle('desk:store', (desk, args) => (args.length === 0 ? desk.store() : invalid()));
  handle('desk:storeAction', (desk, args) => {
    const [action, name] = args;
    if (action === 'backup' && args.length === 1) return desk.storeAction('backup');
    if (action === 'restore' && args.length === 2 && typeof name === 'string' && BACKUP_NAME.test(name)) return desk.storeAction('restore' as StoreAction, name);
    return invalid();
  });
  handle('desk:calendar', (desk, args) => (args.length === 0 ? desk.calendar() : invalid()));
  handle('desk:calendarAction', (desk, args) => {
    const [action] = args;
    if (args.length !== 1 || typeof action !== 'string' || !CALENDAR_ACTIONS.has(action)) invalid();
    return desk.calendarAction(action as CalendarAction);
  });
  handle('desk:drive', (desk, args) => (args.length === 0 ? desk.drive() : invalid()));
  handle('desk:driveAction', (desk, args) => {
    const [action, arg] = args;
    if (args.length === 1 && typeof action === 'string' && DRIVE_PLAIN.has(action)) return desk.driveAction(action as DriveAction);
    if (args.length === 2 && action === 'upload' && typeof arg === 'string' && BACKUP_NAME.test(arg)) return desk.driveAction('upload', arg);
    if (args.length === 2 && action === 'download' && typeof arg === 'string' && DRIVE_ID.test(arg)) return desk.driveAction('download', arg);
    return invalid();
  });
  handle('desk:api', (desk, args) => (args.length === 0 ? desk.api() : invalid()));
  handle('desk:apiAction', (desk, args) => {
    const [action, arg] = args;
    if (args.length === 1 && (action === 'forget' || action === 'check')) return desk.apiAction(action as ApiAction);
    // The key travels once, renderer to main, and is never returned.
    if (args.length === 2 && action === 'save' && typeof arg === 'string' && arg.length <= 300) return desk.apiAction('save', arg);
    if (args.length === 2 && action === 'cap' && typeof arg === 'number') return desk.apiAction('cap', arg);
    if (args.length === 2 && action === 'diagnostic' && typeof arg === 'string' && /^[a-z0-9.-]{3,64}$/.test(arg)) return desk.apiAction('diagnostic', arg);
    return invalid();
  });
  handle('desk:phone', (desk, args) => (args.length === 0 ? desk.phone() : invalid()));
  handle('desk:phoneAction', (desk, args) => {
    const [action, arg] = args;
    if (args.length === 1 && typeof action === 'string' && PHONE_PLAIN.has(action)) return desk.phoneAction(action as PhoneAction);
    if (args.length === 2 && action === 'revoke' && typeof arg === 'string' && UUID.test(arg)) return desk.phoneAction('revoke', arg);
    return invalid();
  });
  handle('desk:drafts', (desk, args) => (args.length === 0 ? desk.drafts() : invalid()));
  handle('desk:draftLog', (desk, args) => (args.length === 0 ? desk.draftLog() : invalid()));
  handle('desk:draftsAction', (desk, args) => {
    const [action, arg] = args;
    if (args.length === 1 && typeof action === 'string' && DRAFTS_PLAIN.has(action)) return desk.draftsAction(action as DraftsAction);
    // review carries the message (validated again by the connector); approve only the full fingerprint.
    if (args.length === 2 && action === 'review' && arg && typeof arg === 'object' && !Array.isArray(arg)) return desk.draftsAction('review', arg as DraftInput);
    if (args.length === 2 && action === 'approve' && typeof arg === 'string' && SHA256.test(arg)) return desk.draftsAction('approve', arg);
    return invalid();
  });
  handle('desk:gmail', (desk, args) => (args.length === 0 ? desk.gmail() : invalid()));
  handle('desk:gmailAction', (desk, args) => {
    const [action] = args;
    if (args.length !== 1 || typeof action !== 'string' || !GMAIL_ACTIONS.has(action)) invalid();
    return desk.gmailAction(action as GmailAction);
  });
  handle('desk:practiceHistory', (desk, args) => (args.length === 0 ? desk.practiceHistory() : invalid()));
  handle('desk:practiceState', (desk, args) => (args.length === 0 ? desk.practiceState() : invalid()));
  handle('desk:practice', (desk, args) => {
    const [action, revision, fingerprint] = args;
    if (typeof action !== 'string' || !PRACTICE_ACTIONS.has(action) || !isCount(revision)) invalid();
    // Only an approval carries a fingerprint, and it must carry one.
    if (action === 'approve') {
      if (args.length !== 3 || typeof fingerprint !== 'string' || !FINGERPRINT.test(fingerprint)) invalid();
      return desk.practice(action, revision, fingerprint);
    }
    if (args.length !== 2) invalid();
    return desk.practice(action as PracticeAction, revision);
  });
}

/** Never throws, so a failed cancel cannot stop the screen lock from being recorded. */
function cancelRuntime(): void {
  try {
    host?.cancelRuntime();
    host?.cancelGmail();
  } catch (error) {
    console.error(`Desk runtime cancel failed: ${safeCode(error)}`);
  }
  const failed = (error: unknown) => console.error(`Desk practice close failed: ${safeCode(error)}`);
  try {
    void host?.closePractice().catch(failed);
  } catch (error) {
    failed(error);
  }
}

function createWindow(): void {
  window = new BrowserWindow({
    width: 1120,
    height: 800,
    minWidth: 360,
    minHeight: 520,
    title: 'The Desk',
    backgroundColor: '#0d1326',
    autoHideMenuBar: true,
    webPreferences: {
      preload: join(__dirname, 'preload.cjs'),
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      webviewTag: false,
    },
  });
  const contents = window.webContents;
  contents.setWindowOpenHandler(() => ({ action: 'deny' }));
  contents.on('will-navigate', (event) => event.preventDefault());
  contents.on('will-frame-navigate', (event) => event.preventDefault());
  contents.on('will-redirect', (event) => event.preventDefault());
  contents.on('will-attach-webview', (event) => event.preventDefault());
  window.on('closed', () => {
    window = null;
    cancelRuntime();
  });
  void window.loadFile(indexPath);
}

function setLocked(locked: boolean): void {
  try {
    host?.setLocked(locked);
  } catch (error) {
    console.error(`Desk lock update failed: ${safeCode(error)}`);
    // A shell that cannot record a screen lock must not stay usable.
    if (locked) app.quit();
  }
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (!window) return;
    if (window.isMinimized()) window.restore();
    window.focus();
  });
  app.on('window-all-closed', () => app.quit());
  // Quit only after the practice browser and portal are stopped and settled.
  let practiceClosed = false;
  app.on('before-quit', (event) => {
    if (practiceClosed || !host) return;
    event.preventDefault();
    practiceClosed = true;
    const failed = (error: unknown) => console.error(`Desk practice close failed: ${safeCode(error)}`);
    void Promise.allSettled([host.closePractice().catch(failed), host.closePhone()]).finally(() => app.quit());
  });

  app.whenReady().then(() => {
    session.defaultSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
    session.defaultSession.setPermissionCheckHandler(() => false);
    session.defaultSession.setDevicePermissionHandler(() => false);

    // DESK_TEST_MEMORY_VAULT keeps the Gmail token in memory only (tests on machines without an OS secret store).
    const memory = process.env.DESK_TEST_MEMORY_VAULT === '1';
    const vault = memory ? new MemoryVault() : new SafeStorageVault(app.getPath('userData'));
    const vaultFor = (provider: 'calendar' | 'drive' | 'drafts' | 'phone' | 'anthropic-api') => (memory ? new MemoryVault() : new SafeStorageVault(app.getPath('userData'), 'local', provider));
    host = new Host(join(app.getPath('userData'), 'desk.sqlite3'), undefined, vault, (url) => shell.openExternal(url), vaultFor);
    if (powerMonitor.getSystemIdleState(60) === 'locked') setLocked(true);
    powerMonitor.on('lock-screen', () => {
      cancelRuntime();
      setLocked(true);
    });
    powerMonitor.on('unlock-screen', () => {
      // Unlocking never resumes a run. Reload so the view shows the current state.
      setLocked(false);
      window?.webContents.reload();
    });

    registerIpc();
    createWindow();
  }).catch((error: unknown) => {
    dialog.showErrorBox('The Desk could not start', `Error code: ${safeCode(error)}`);
    app.exit(1);
  });
}
