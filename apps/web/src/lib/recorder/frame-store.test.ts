import { describe, expect, it } from "vitest";

import { IdbFrameStore, MemoryFrameStore } from "./frame-store";

describe("memory frame buffer", () => {
  it("orders replay, limits batches and acknowledges only a contiguous prefix", async () => {
    const store = new MemoryFrameStore();
    expect(await store.maxSeq()).toBe(-1);
    for (const seq of [8, 2, 4, 3]) await store.put(seq, Uint8Array.of(seq));
    expect((await store.list(3, 2)).map(([seq]) => seq)).toEqual([3, 4]);
    await store.ack(3);
    expect((await store.list(0, 100)).map(([seq]) => seq)).toEqual([4, 8]);
    expect(await store.maxSeq()).toBe(8);
    expect(await store.count()).toBe(2);
    await store.clear();
    expect(await store.count()).toBe(0);
    expect(await store.maxSeq()).toBe(-1);
  });

  it("keeps independent bytes when the capture or replay caller reuses its array", async () => {
    const store = new MemoryFrameStore();
    const frame = Uint8Array.of(12);
    await store.put(0, frame);
    frame[0] = 99;
    const listed = await store.list(0, 1);
    expect(listed[0]![1][0]).toBe(12);
    listed[0]![1][0] = 33;
    expect((await store.list(0, 1))[0]![1][0]).toBe(12);
  });
});

/** A request/transaction test double: request success deliberately precedes commit. */
function indexedDbWrite() {
  const request = { result: undefined, onsuccess: null, onerror: null } as unknown as IDBRequest;
  const transaction = {
    error: null,
    oncomplete: null,
    onabort: null,
    onerror: null,
    objectStore: () => ({ put: () => request }),
  } as unknown as IDBTransaction;
  const database = { transaction: () => transaction } as unknown as IDBDatabase;
  const factory = {
    open: () => {
      const open = { result: database, onsuccess: null } as unknown as IDBOpenDBRequest;
      queueMicrotask(() => open.onsuccess?.call(open, new Event("success")));
      return open;
    },
  } as unknown as IDBFactory;
  return { store: new IdbFrameStore("recording", factory), request, transaction };
}

async function settle() {
  for (let i = 0; i < 10; i++) await Promise.resolve();
}

describe("IndexedDB durability", () => {
  it("resolves put only after the transaction commits", async () => {
    const { store, request, transaction } = indexedDbWrite();
    let saved = false;
    const put = store.put(0, Uint8Array.of(1)).then(() => {
      saved = true;
    });
    await settle();
    request.onsuccess?.call(request, new Event("success"));
    await settle();
    expect(saved).toBe(false);
    transaction.oncomplete?.call(transaction, new Event("complete"));
    await put;
    expect(saved).toBe(true);
  });

  it("rejects a write that succeeds as a request but aborts before commit", async () => {
    const { store, request, transaction } = indexedDbWrite();
    const put = store.put(0, Uint8Array.of(1));
    const rejected = expect(put).rejects.toThrow("transaction aborted");
    await settle();
    request.onsuccess?.call(request, new Event("success"));
    transaction.onabort?.call(transaction, new Event("abort"));
    await rejected;
  });
});
