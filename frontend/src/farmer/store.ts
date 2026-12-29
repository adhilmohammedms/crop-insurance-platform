/** A very small wrapper around IndexedDB. If the browser has none (private mode), everything stays in memory. */

const memory = new Map<string, unknown>();
let opening: Promise<IDBDatabase | null> | null = null;

function open(): Promise<IDBDatabase | null> {
  return (opening ??= new Promise((resolve) => {
    try {
      const request = indexedDB.open("cropshield", 1);
      request.onupgradeneeded = () => request.result.createObjectStore("items");
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => resolve(null);
      request.onblocked = () => resolve(null);
    } catch {
      resolve(null);
    }
  }));
}

async function run<T>(mode: IDBTransactionMode, action: (items: IDBObjectStore) => IDBRequest<T>): Promise<T | undefined> {
  const db = await open();
  if (!db) return undefined;
  return new Promise((resolve, reject) => {
    const change = db.transaction("items", mode);
    const request = action(change.objectStore("items"));
    change.oncomplete = () => resolve(request.result);
    change.onerror = change.onabort = () => reject(change.error);
  });
}

export async function put(key: string, value: unknown): Promise<boolean> {
  memory.set(key, value);
  try {
    if ((await run("readwrite", (s) => s.put(value, key))) === undefined) return false;
    memory.delete(key);
    return true;
  } catch {
    return false; // storage is full: keep it in memory for as long as the app is open
  }
}
export async function get<T>(key: string): Promise<T | undefined> {
  if (memory.has(key)) return memory.get(key) as T;
  return (await run("readonly", (s) => s.get(key)).catch(() => undefined)) as T | undefined;
}
export async function remove(key: string): Promise<void> {
  memory.delete(key);
  await run("readwrite", (s) => s.delete(key)).catch(() => undefined);
}
export async function keys(prefix: string): Promise<string[]> {
  const stored = ((await run("readonly", (s) => s.getAllKeys()).catch(() => undefined)) ?? []) as string[];
  return [...new Set([...stored, ...memory.keys()])].filter((k) => k.startsWith(prefix));
}
