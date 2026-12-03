// IndexedDB implementation of the MemoryStore interface (frame-buffer.js).
const DB_NAME = "recorder-spike";
const STORE = "frames";

function request(req) {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

export class IdbStore {
  static async open() {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE);
    return new IdbStore(await request(req));
  }
  constructor(db) {
    this.db = db;
  }
  tx(mode) {
    return this.db.transaction(STORE, mode).objectStore(STORE);
  }
  put(seq, frame) {
    return request(this.tx("readwrite").put(frame, seq));
  }
  deleteUpTo(seq) {
    return request(this.tx("readwrite").delete(IDBKeyRange.upperBound(seq)));
  }
  getFrom(seq) {
    return request(this.tx("readonly").getAll(IDBKeyRange.lowerBound(seq)));
  }
  count() {
    return request(this.tx("readonly").count());
  }
  clear() {
    return request(this.tx("readwrite").clear());
  }
}
