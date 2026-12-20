/**
 * The Gmail refresh token, encrypted by the OS: DPAPI on Windows, Keychain on macOS,
 * the desktop secret store on Linux. Linux's plaintext fallback is refused. Bound to
 * this installation's workspace and provider by its file name; never in logs or IPC.
 */
import { safeStorage } from 'electron';
import { mkdirSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import type { Vault } from './gmail';

export class SafeStorageVault implements Vault {
  private readonly file: string;
  constructor(dataDir: string, workspace = 'local', provider = 'gmail') {
    this.file = path.join(dataDir, 'connections', `${workspace}.${provider}.vault`);
    // An interrupted write leaves a temporary file: remove it, it may hold an encrypted token.
    try {
      for (const name of readdirSync(path.dirname(this.file))) if (name.startsWith(`${path.basename(this.file)}.`) && name.endsWith('.tmp')) rmSync(path.join(path.dirname(this.file), name), { force: true });
    } catch { /* no connections folder yet */ }
  }
  available(): boolean {
    if (!safeStorage.isEncryptionAvailable()) return false;
    const backend = process.platform === 'linux' ? safeStorage.getSelectedStorageBackend?.() : null;
    return backend !== 'basic_text' && backend !== 'unknown';
  }
  get(): string | null {
    let sealed: Buffer;
    try { sealed = readFileSync(this.file); } catch { return null; }
    if (!this.available()) return null;      // the secret store may be locked: keep the file for later
    try { return safeStorage.decryptString(sealed); } catch {
      // Unreadable here (another user, machine or a damaged file): it can never be used, so remove it.
      this.delete();
      return null;
    }
  }
  set(value: string): void {
    if (!this.available()) throw new Error('GMAIL_VAULT_UNAVAILABLE');
    mkdirSync(path.dirname(this.file), { recursive: true });
    const tmp = `${this.file}.${process.pid}.tmp`;
    writeFileSync(tmp, safeStorage.encryptString(value), { mode: 0o600 });
    renameSync(tmp, this.file);
  }
  delete(): void { rmSync(this.file, { force: true }); }
}
