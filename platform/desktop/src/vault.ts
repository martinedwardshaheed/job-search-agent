/**
 * The Gmail refresh token, encrypted by the OS: DPAPI on Windows, Keychain on macOS,
 * the desktop secret store on Linux. Linux's plaintext fallback is refused. Bound to
 * this installation's workspace and provider by its file name; never in logs or IPC.
 */
import { safeStorage } from 'electron';
import { mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import type { Vault } from './gmail';

export class SafeStorageVault implements Vault {
  private readonly file: string;
  constructor(dataDir: string, workspace = 'local', provider = 'gmail') {
    this.file = path.join(dataDir, 'connections', `${workspace}.${provider}.vault`);
  }
  available(): boolean {
    if (!safeStorage.isEncryptionAvailable()) return false;
    const backend = process.platform === 'linux' ? safeStorage.getSelectedStorageBackend?.() : null;
    return backend !== 'basic_text' && backend !== 'unknown';
  }
  get(): string | null {
    try { return safeStorage.decryptString(readFileSync(this.file)); } catch { return null; }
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
