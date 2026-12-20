/**
 * The serial owner of browser input, with the semantics of P0's tested Gate
 * (platform/p0/gate.cjs): one input at a time, an owner, and a control revision.
 *
 * take() bumps the revision synchronously, so every input already queued for the
 * previous owner is refused at once, then resolves only after the input that is
 * running finishes. That is the acknowledgement that the new owner has control.
 */
export type Actor = 'agent' | 'human';

export class InputGate {
  owner: Actor = 'agent';
  revision = 0;
  private stopped = false;
  private tail: Promise<unknown> = Promise.resolve();

  private serialize<T>(fn: () => Promise<T> | T): Promise<T> {
    const next = this.tail.then(fn);
    this.tail = next.catch(() => undefined);
    return next;
  }

  take(owner: Actor): Promise<number> {
    if (owner !== 'agent' && owner !== 'human') return Promise.reject(new Error('INVALID_OWNER'));
    if (this.stopped) return Promise.reject(new Error('PRACTICE_CLOSED'));
    const revision = ++this.revision;
    return this.serialize(() => {
      if (revision === this.revision) this.owner = owner;
      return revision;
    });
  }

  /** Runs one input for `actor`, only if it still owns control at `revision`. */
  run<T>(actor: Actor, revision: number, fn: () => Promise<T> | T): Promise<T> {
    return this.serialize(() => {
      if (this.stopped || this.owner !== actor || revision !== this.revision) throw new Error('STALE_CONTROL');
      return fn();
    });
  }

  /** Reads (page state, screenshots) never interleave with an input. */
  read<T>(fn: () => Promise<T> | T): Promise<T> {
    return this.serialize(() => {
      if (this.stopped) throw new Error('PRACTICE_CLOSED');
      return fn();
    });
  }

  /** Refuses everything queued or later; resolves once the running input is done. */
  stop(): Promise<void> {
    this.stopped = true;
    this.revision++;
    return this.serialize(() => undefined);
  }
}
