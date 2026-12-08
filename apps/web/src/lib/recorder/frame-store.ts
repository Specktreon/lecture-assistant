/**
 * Frames recorded but not yet confirmed by the server. They survive a dropped network
 * (and, in IndexedDB, a reloaded page) and are resent until acknowledged.
 */
export interface FrameStore {
  put(seq: number, frame: Uint8Array): Promise<void>;
  /** Forget every frame up to and including `seq` (the server has them). */
  ack(seq: number): Promise<void>;
  /** Stored frames in order, from `fromSeq`, at most `limit`. */
  list(fromSeq: number, limit: number): Promise<Array<[number, Uint8Array]>>;
  /** Highest stored frame number, or -1. */
  maxSeq(): Promise<number>;
  count(): Promise<number>;
  clear(): Promise<void>;
}

export class MemoryFrameStore implements FrameStore {
  private frames = new Map<number, Uint8Array>();

  async put(seq: number, frame: Uint8Array) {
    this.frames.set(seq, frame.slice());
  }

  async ack(seq: number) {
    for (const key of this.frames.keys()) if (key <= seq) this.frames.delete(key);
  }

  async list(fromSeq: number, limit: number) {
    return [...this.frames.entries()]
      .filter(([seq]) => seq >= fromSeq)
      .sort((a, b) => a[0] - b[0])
      .slice(0, limit)
      .map(([seq, frame]): [number, Uint8Array] => [seq, frame.slice()]);
  }

  async maxSeq() {
    let max = -1;
    for (const key of this.frames.keys()) max = Math.max(max, key);
    return max;
  }

  async count() {
    return this.frames.size;
  }

  async clear() {
    this.frames.clear();
  }
}

const DB_NAME = "lecture-recorder";
const STORE = "frames";

function request<T>(req: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

function committed(transaction: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    transaction.oncomplete = () => resolve();
    transaction.onabort = () =>
      reject(transaction.error ?? new Error("Audio buffer transaction aborted"));
    transaction.onerror = () =>
      reject(transaction.error ?? new Error("Audio buffer transaction failed"));
  });
}

/** IndexedDB store, one per recording session (key: [sessionId, seq]). */
export class IdbFrameStore implements FrameStore {
  private db: Promise<IDBDatabase>;

  constructor(
    private readonly sessionId: string,
    factory: IDBFactory = indexedDB,
  ) {
    this.db = new Promise((resolve, reject) => {
      const open = factory.open(DB_NAME, 1);
      open.onupgradeneeded = () => open.result.createObjectStore(STORE);
      open.onsuccess = () => resolve(open.result);
      open.onerror = () => reject(open.error);
    });
  }

  private range(from: number, to: number) {
    return IDBKeyRange.bound([this.sessionId, from], [this.sessionId, to]);
  }

  private async store(mode: IDBTransactionMode) {
    return (await this.db).transaction(STORE, mode).objectStore(STORE);
  }

  private async write<T>(operation: (store: IDBObjectStore) => IDBRequest<T>) {
    const transaction = (await this.db).transaction(STORE, "readwrite");
    const done = committed(transaction);
    await Promise.all([request(operation(transaction.objectStore(STORE))), done]);
  }

  async put(seq: number, frame: Uint8Array) {
    await this.write((store) => store.put(frame, [this.sessionId, seq]));
  }

  async ack(seq: number) {
    if (seq >= 0) await this.write((store) => store.delete(this.range(0, seq)));
  }

  async list(fromSeq: number, limit: number) {
    const store = await this.store("readonly");
    const range = this.range(fromSeq, Number.MAX_SAFE_INTEGER);
    const [keys, values] = await Promise.all([
      request(store.getAllKeys(range, limit)),
      request(store.getAll(range, limit)),
    ]);
    return keys.map((key, i): [number, Uint8Array] => [
      (key as [string, number])[1],
      new Uint8Array(values[i] as ArrayBuffer | Uint8Array),
    ]);
  }

  async maxSeq() {
    const store = await this.store("readonly");
    const cursor = await request(
      store.openKeyCursor(this.range(0, Number.MAX_SAFE_INTEGER), "prev"),
    );
    return cursor ? (cursor.key as [string, number])[1] : -1;
  }

  async count() {
    return request((await this.store("readonly")).count(this.range(0, Number.MAX_SAFE_INTEGER)));
  }

  async clear() {
    await this.write((store) => store.delete(this.range(0, Number.MAX_SAFE_INTEGER)));
  }
}
