/**
 * P8 Google Drive: off-site copies of The Desk's own backups, nothing else.
 *
 * Scope drive.file only: Google lets the app see and change just the files it created, never the
 * person's other Drive files. Every action is pressed by the person: copy one local backup up, list
 * the copies, download one. Uploads go to a "The Desk backups" folder the app creates, tagged with
 * appProperties; a download is checked against Drive's MD5, then handed to the store, which keeps it
 * only if it is an intact backup of the format its name states. Nothing is deleted in Drive.
 */
import { createHash, randomBytes } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import type { DriveAction, DriveFile, DriveSnapshot } from './contracts';
import { coded, googleFetch, GoogleAccount, type OAuthEndpoints } from './google';
import type { Vault } from './gmail';

export const DRIVE_SCOPE = 'https://www.googleapis.com/auth/drive.file';
export const BACKUP_NAME = /^desk-(daily|manual|pre-update)-v([0-9]{1,3})-([0-9]{8}T[0-9]{12}Z)\.sqlite3$/;
const DRIVE_ID = /^[A-Za-z0-9_-]{10,128}$/;
const MAX_BYTES = 50 * 1024 * 1024;
const FOLDER = 'The Desk backups';

export interface DriveOptions {
  clientId: string | null; clientSecret?: string | null;
  endpoints: OAuthEndpoints & { drive: string };
  vault: Vault; open: (url: string) => Promise<void>;
  backupsDir: string;
  /** Hands a downloaded file (backups/<tmp>) to the store, which validates and renames it. */
  importBackup: (name: string, tmp: string) => void;
  consentTimeout?: number; backoff?: number;
}

export class DriveConnector {
  private account: GoogleAccount;
  private busy = false;
  private lastError: string | null = null;
  private files: DriveFile[] | null = null;
  private folderId: string | null = null;
  private done: string | null = null;
  private generation = 0;
  private controller = new AbortController();

  constructor(private readonly o: DriveOptions) {
    this.account = new GoogleAccount({ clientId: o.clientId, clientSecret: o.clientSecret, endpoints: o.endpoints, vault: o.vault, open: o.open,
      scope: DRIVE_SCOPE, prefix: 'DRIVE', label: 'Drive access for backups', consentTimeout: o.consentTimeout });
  }

  snapshot(): DriveSnapshot {
    return { status: this.account.status, scopes: [...this.account.scopes], busy: this.busy, lastError: this.lastError,
      files: this.files ? structuredClone(this.files) : null, done: this.done };
  }

  async act(action: DriveAction, arg?: string): Promise<DriveSnapshot> {
    if (action === 'cancel') { this.cancel(); return this.snapshot(); }
    if (action === 'disconnect' || action === 'revoke') {
      this.cancel();
      this.lastError = await this.account.disconnect(action === 'revoke');
      this.files = null; this.folderId = null; this.done = null;
      return this.snapshot();
    }
    if (this.busy) throw new Error('DRIVE_BUSY');
    this.busy = true;
    const generation = this.generation;
    const alive = () => { if (generation !== this.generation) throw new Error('DRIVE_CANCELLED'); };
    try {
      this.done = null;
      if (action === 'connect') { await this.account.connect(alive, this.controller.signal); this.files = null; }
      else if (action === 'list') await this.list(alive);
      else if (action === 'upload') await this.upload(arg, alive);
      else if (action === 'download') await this.download(arg, alive);
      else throw new Error('INVALID_REQUEST');
      this.lastError = null;
    } catch (error) {
      const code = coded(error, 'DRIVE_ERROR');
      if (generation === this.generation) this.lastError = code;
      if (this.account.status === 'reconnect') { this.files = null; this.folderId = null; }
      throw new Error(code);
    } finally {
      if (generation === this.generation) this.busy = false;
    }
    return this.snapshot();
  }

  cancel(): void {
    this.generation += 1;
    this.controller.abort();
    this.controller = new AbortController();
    this.account.cancel();
    this.busy = false;
  }

  private api(rest: string): string { return `${this.o.endpoints.drive.replace(/\/$/, '')}/drive/v3/${rest}`; }
  private get(url: string, alive: () => void): Promise<Response> {
    return googleFetch(this.account, 'DRIVE', url, { method: 'GET', signal: this.controller.signal }, alive, this.o.backoff);
  }

  private async list(alive: () => void): Promise<void> {
    const url = new URL(this.api('files'));
    url.search = new URLSearchParams({
      q: "appProperties has { key='desk' and value='backup' } and trashed=false", spaces: 'drive', pageSize: '50',
      orderBy: 'createdTime desc', fields: 'files(id,name,size,createdTime,md5Checksum)',
    }).toString();
    const data = await (await this.get(url.href, alive)).json().catch(() => null) as { files?: unknown[] } | null;
    if (!data || !Array.isArray(data.files)) throw new Error('DRIVE_PROTOCOL_ERROR');
    alive();
    // Only files that look exactly like Desk backups are offered; anything else is ignored.
    this.files = data.files.flatMap((f: any) => {
      const m = typeof f?.name === 'string' ? BACKUP_NAME.exec(f.name) : null;
      if (!m || typeof f.id !== 'string' || !DRIVE_ID.test(f.id)) return [];
      return [{ id: f.id, name: f.name, kind: m[1] as DriveFile['kind'], schema: Number(m[2]), size: Number(f.size ?? 0) || null,
        created: typeof f.createdTime === 'string' ? f.createdTime : null, md5: typeof f.md5Checksum === 'string' ? f.md5Checksum : null }];
    });
  }

  /** The app's own folder, found by its tag or created once. */
  private async folder(alive: () => void): Promise<string> {
    if (this.folderId) return this.folderId;
    const url = new URL(this.api('files'));
    url.search = new URLSearchParams({ q: "appProperties has { key='desk' and value='folder' } and trashed=false", spaces: 'drive', fields: 'files(id)', pageSize: '1' }).toString();
    const found = await (await this.get(url.href, alive)).json().catch(() => null) as { files?: { id?: string }[] } | null;
    const existing = found?.files?.[0]?.id;
    if (typeof existing === 'string' && DRIVE_ID.test(existing)) return (this.folderId = existing);
    const res = await googleFetch(this.account, 'DRIVE', `${this.api('files')}?fields=id`, {
      method: 'POST', signal: this.controller.signal, headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: FOLDER, mimeType: 'application/vnd.google-apps.folder', appProperties: { desk: 'folder' } }),
    }, alive, this.o.backoff);
    const made = await res.json().catch(() => null) as { id?: string } | null;
    if (typeof made?.id !== 'string' || !DRIVE_ID.test(made.id)) throw new Error('DRIVE_PROTOCOL_ERROR');
    return (this.folderId = made.id);
  }

  private async upload(name: string | undefined, alive: () => void): Promise<void> {
    const m = typeof name === 'string' ? BACKUP_NAME.exec(name) : null;
    if (!m) throw new Error('DRIVE_FILE_UNKNOWN');
    const file = path.join(this.o.backupsDir, name!);
    let bytes: Buffer;
    try { bytes = fs.readFileSync(file); } catch { throw new Error('DRIVE_FILE_UNKNOWN'); }
    if (bytes.length > MAX_BYTES) throw new Error('DRIVE_FILE_TOO_LARGE');
    if (!bytes.subarray(0, 16).equals(Buffer.from('SQLite format 3\0'))) throw new Error('DRIVE_FILE_UNKNOWN');
    if (this.files?.some((f) => f.name === name)) throw new Error('DRIVE_ALREADY_COPIED');
    const parent = await this.folder(alive);
    const boundary = `desk-${randomBytes(12).toString('hex')}`;
    const meta = { name, parents: [parent], mimeType: 'application/octet-stream', appProperties: { desk: 'backup', schema: m[2], kind: m[1] } };
    const body = Buffer.concat([
      Buffer.from(`--${boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n${JSON.stringify(meta)}\r\n--${boundary}\r\nContent-Type: application/octet-stream\r\n\r\n`),
      bytes, Buffer.from(`\r\n--${boundary}--`),
    ]);
    const url = `${this.o.endpoints.drive.replace(/\/$/, '')}/upload/drive/v3/files?uploadType=multipart&fields=id,name,md5Checksum`;
    const res = await googleFetch(this.account, 'DRIVE', url, { method: 'POST', signal: this.controller.signal,
      headers: { 'Content-Type': `multipart/related; boundary=${boundary}` }, body }, alive, this.o.backoff);
    const made = await res.json().catch(() => null) as { id?: string; md5Checksum?: string } | null;
    // Drive's own checksum must match what was sent; otherwise the copy is not trusted.
    if (typeof made?.id !== 'string' || made.md5Checksum !== createHash('md5').update(bytes).digest('hex')) throw new Error('DRIVE_UPLOAD_UNVERIFIED');
    this.done = name!;
    await this.list(alive);
  }

  private async download(id: string | undefined, alive: () => void): Promise<void> {
    const file = this.files?.find((f) => f.id === id);         // only a copy from the last listing
    if (!file) throw new Error('DRIVE_FILE_UNKNOWN');
    if (file.size !== null && file.size > MAX_BYTES) throw new Error('DRIVE_FILE_TOO_LARGE');
    if (fs.existsSync(path.join(this.o.backupsDir, file.name))) throw new Error('BACKUP_EXISTS');
    const res = await this.get(this.api(`files/${encodeURIComponent(file.id)}?alt=media`), alive);
    const bytes = Buffer.from(await res.arrayBuffer());
    alive();
    if (bytes.length > MAX_BYTES) throw new Error('DRIVE_FILE_TOO_LARGE');
    if (!file.md5 || createHash('md5').update(bytes).digest('hex') !== file.md5) throw new Error('DRIVE_DOWNLOAD_UNVERIFIED');
    fs.mkdirSync(this.o.backupsDir, { recursive: true });
    const tmp = `download-${randomBytes(8).toString('hex')}.tmp`;
    fs.writeFileSync(path.join(this.o.backupsDir, tmp), bytes, { mode: 0o600 });
    this.o.importBackup(file.name, tmp);                         // throws BACKUP_UNUSABLE and removes it if not intact
    this.done = file.name;
  }
}
