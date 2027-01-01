import "fake-indexeddb/auto";
import { beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "../shared/api";
import { closeAll, DraftKeeper, emptyDraft, inBackground, openDraft, sendWaiting, watchDrafts } from "./drafts";
import * as store from "./store";

const calls = vi.hoisted(() => ({ api: vi.fn(), upload: vi.fn() }));
vi.mock("../shared/api", async (original) => ({ ...(await original<typeof import("../shared/api")>()), ...calls }));

const offline = () => new ApiError(0, "offline", "No internet connection.");
const photo = () => new File([new Uint8Array(20)], "field.jpg", { type: "image/jpeg" });
const settle = () => vi.waitFor(() => undefined);
let farmer = 0;
beforeEach(() => {
  farmer += 1;
  closeAll();
  inBackground(null);
  calls.api.mockReset().mockResolvedValue({});
  calls.upload.mockReset().mockResolvedValue({ id: "server-1" });
});
const start = (change = {}) => openDraft(`f${farmer}`, "new", () => emptyDraft("new", change));

test("a half-filled claim is still there after the app was closed", async () => {
  const keeper = await start();
  keeper.update({ policy_id: "p1", description: "Water in the field" });
  await keeper.add(photo(), "photo");
  await vi.waitFor(() => expect(keeper.draft.files[0].server).toBeTruthy());
  await vi.waitFor(async () => expect((await DraftKeeper.load(`f${farmer}`, "new"))?.files[0]?.server).toBeTruthy());
  closeAll();                                                        // like opening the app again
  const again = await start();
  expect(again).not.toBe(keeper);
  expect(again.draft).toMatchObject({ policy_id: "p1", description: "Water in the field", key: keeper.draft.key });
  expect(again.draft.files).toHaveLength(1);
});

test("an upload is tried again with the same key when the network was lost", async () => {
  calls.upload.mockRejectedValueOnce(offline()).mockResolvedValue({ id: "server-1" });
  const keeper = await start();
  await keeper.add(photo(), "photo");
  await vi.waitFor(() => expect(keeper.live.waiting).toBe(true));
  void keeper.work();                                                // what the "online" event does
  await vi.waitFor(() => expect(keeper.draft.files[0].server).toBeTruthy());
  const keys = calls.upload.mock.calls.map(([, form]) => (form as FormData).get("client_key"));
  expect(keys).toEqual([keeper.draft.files[0].key, keeper.draft.files[0].key]);
});

test("a picture the server refuses shows the reason and is not sent again", async () => {
  calls.upload.mockRejectedValue(new ApiError(422, "unreadable_image", "This file cannot be opened."));
  const keeper = await start();
  await keeper.add(photo(), "photo");
  await vi.waitFor(() => expect(keeper.draft.files[0].error).toBe("This file cannot be opened."));
  await settle();
  expect(calls.upload).toHaveBeenCalledTimes(1);
});

test("pressing send twice sends one claim, and the draft is gone afterwards", async () => {
  const keeper = await start({ policy_id: "p1", date: "2026-01-02", time: "06:30" });
  const sent = vi.fn();
  keeper.onSent = sent;
  calls.api.mockResolvedValue({ code: "CLM-1" });
  keeper.send();
  keeper.send();
  await vi.waitFor(() => expect(sent).toHaveBeenCalledWith({ code: "CLM-1" }));
  expect(calls.api.mock.calls.filter(([path]) => path === "/farmer/claims")).toHaveLength(1);
  expect(calls.api.mock.calls[0][1].body.damage_at).toBe("2026-01-02T06:30:00+05:30");
  expect(await DraftKeeper.load(`f${farmer}`, "new")).toBeUndefined();
  expect(await start()).not.toBe(keeper);                            // "Report damage" opens a new, empty form
});

test("send without internet waits, then sends with the same key", async () => {
  calls.api.mockRejectedValueOnce(offline()).mockResolvedValue({ code: "CLM-2" });
  const keeper = await start({ policy_id: "p1", date: "2026-01-02", time: "06:30" });
  const sent = vi.fn();
  keeper.onSent = sent;
  keeper.send();
  await vi.waitFor(() => expect(keeper.live.waiting).toBe(true));
  expect(keeper.draft.send).toBe(true);
  void keeper.work();
  await vi.waitFor(() => expect(sent).toHaveBeenCalled());
  const keys = calls.api.mock.calls.map(([, o]) => o.body.key);
  expect(new Set(keys)).toEqual(new Set([keeper.draft.key]));
});

test("a refused claim stays on the phone with the message", async () => {
  calls.api.mockRejectedValue(new ApiError(409, "duplicate_claim", "You already sent a claim for this field and date.", "damage_at", { claim: "CLM-9" }));
  const keeper = await start({ policy_id: "p1", date: "2026-01-02", time: "06:30" });
  keeper.send();
  await vi.waitFor(() => expect(keeper.draft.problem).toMatchObject({ field: "damage_at", claim: "CLM-9" }));
  expect(keeper.draft.send).toBe(false);
  expect(await DraftKeeper.load(`f${farmer}`, "new")).toBeTruthy();
});

test("a new aerial image of a flood is checked at once, other causes are not", async () => {
  calls.api.mockResolvedValue({ id: "scan-1" });
  const keeper = await start({ cause: "flood" });
  await keeper.add(photo(), "aerial", "infrared");
  await vi.waitFor(() => expect(keeper.draft.files[0].scan).toBe("scan-1"));
  keeper.update({ cause: "pest" });
  await keeper.add(photo(), "aerial", "colour");
  await vi.waitFor(() => expect(keeper.draft.files[1].server).toBeTruthy());
  await settle();
  expect(calls.api).toHaveBeenCalledTimes(1);
});

const ready = { policy_id: "p1", date: "2026-01-02", time: "06:30" };
const missing = (ids: string[]) => new ApiError(422, "file_missing", "A picture is no longer on the server.", "files", { missing: ids });

test("the phone keeps its copy until the claim has arrived, and uploads again what the server deleted", async () => {
  const before = await store.keys("blob:");
  calls.upload.mockResolvedValueOnce({ id: "old" }).mockResolvedValueOnce({ id: "new" });
  const keeper = await start(ready);
  await keeper.add(photo(), "photo");
  await vi.waitFor(() => expect(keeper.draft.files[0].server?.id).toBe("old"));
  const key = keeper.draft.files[0].key;
  expect(await store.get("blob:" + key)).toBeTruthy();
  calls.api.mockRejectedValueOnce(missing(["old"])).mockResolvedValue({ code: "CLM-3" });
  const sent = vi.fn();
  keeper.onSent = sent;
  keeper.send();
  await vi.waitFor(() => expect(sent).toHaveBeenCalled());
  expect(calls.api.mock.calls.at(-1)![1].body.files).toEqual(["new"]);
  const keys = calls.upload.mock.calls.map(([, form]) => (form as FormData).get("client_key"));
  expect(keys[1]).not.toBe(keys[0]);
  expect(await store.keys("blob:")).toEqual(before);
});

test("a picture that is missing again and again does not send for ever", async () => {
  let n = 0;
  calls.upload.mockImplementation(async () => ({ id: `s${++n}` }));
  const keeper = await start(ready);
  await keeper.add(photo(), "photo");
  await vi.waitFor(() => expect(keeper.draft.files[0].server).toBeTruthy());
  calls.api.mockImplementation(async (_: string, o: { body: { files: string[] } }) => { throw missing(o.body.files); });
  keeper.send();
  await vi.waitFor(() => expect(keeper.draft.problem?.code).toBe("file"));
  expect(calls.upload).toHaveBeenCalledTimes(2);
  expect(keeper.draft.files[0].error).toMatch(/no longer on the phone/);
});

test("a claim sent in the background is announced, and so is one that was refused", async () => {
  const [sent, refused, changed] = [vi.fn(), vi.fn(), vi.fn()];
  inBackground({ sent, refused });
  const stop = watchDrafts(changed);
  calls.api.mockResolvedValue({ code: "CLM-4" });
  (await start(ready)).send();
  await vi.waitFor(() => expect(sent).toHaveBeenCalledWith({ code: "CLM-4" }));
  calls.api.mockRejectedValue(new ApiError(422, "too_late", "The claim is too late."));
  const keeper = await start(ready);
  changed.mockClear();
  keeper.send();
  await vi.waitFor(() => expect(refused).toHaveBeenCalled());
  expect(changed).toHaveBeenCalled();
  expect(keeper.draft.problem?.message).toBe("The claim is too late.");
  stop();
});

test("nothing is sent while nobody is logged in, and it goes on after the login", async () => {
  calls.api.mockRejectedValue(new ApiError(401, "other_account", "Somebody else is logged in."));
  const keeper = await start(ready);
  keeper.send();
  await vi.waitFor(() => expect(calls.api).toHaveBeenCalledTimes(1));
  await new Promise((r) => setTimeout(r, 30));
  expect(keeper.live.waiting).toBe(false);
  expect(keeper.draft.send).toBe(true);
  const sent = vi.fn();
  inBackground({ sent, refused: vi.fn() });
  calls.api.mockResolvedValue({ code: "CLM-5" });
  await sendWaiting(`f${farmer}`);
  await vi.waitFor(() => expect(sent).toHaveBeenCalled());
});

test("the newest window takes a draft over, the older one stops saving", async () => {
  const older = await start({ description: "first" });
  older.update({ description: "typed in the first window" });
  await vi.waitFor(async () => expect((await DraftKeeper.load(`f${farmer}`, "new"))?.description).toBe("typed in the first window"));
  vi.resetModules();                                                 // a second window has its own copy of the program
  const other = await import("./drafts");
  expect(await other.sendWaiting(`f${farmer}`)).toBeUndefined();     // does not take a draft away from an open form
  expect(older.live.elsewhere).toBe(false);
  const newer = await other.openDraft(`f${farmer}`, "new", () => emptyDraft("new"));
  expect(newer.draft.description).toBe("typed in the first window");
  await vi.waitFor(() => expect(older.live.elsewhere).toBe(true));
  newer.update({ description: "newer" });
  older.update({ description: "older" });
  await new Promise((r) => setTimeout(r, 30));
  expect((await DraftKeeper.load(`f${farmer}`, "new"))?.description).toBe("newer");
  other.closeAll();
});

test("a full phone is noticed", async () => {
  const keeper = await start();
  const put = vi.spyOn(IDBObjectStore.prototype, "put").mockImplementation(() => { throw new DOMException("full", "QuotaExceededError"); });
  calls.upload.mockRejectedValue(offline());
  await keeper.add(photo(), "photo");
  await vi.waitFor(() => expect(keeper.live.saved).toBe(false));
  put.mockRestore();
  expect(await store.get("blob:" + keeper.draft.files[0].key)).toBeTruthy();   // still usable while the app is open
});

test("the other kind of aerial image can be chosen without picking the file again", async () => {
  const keeper = await start();
  await keeper.add(photo(), "aerial", "colour");
  await vi.waitFor(() => expect(keeper.draft.files[0].server).toBeTruthy());
  await keeper.retype(keeper.draft.files[0].key, "infrared");
  await vi.waitFor(() => expect(keeper.draft.files[0].server).toBeTruthy());
  expect(keeper.draft.files).toHaveLength(1);
  expect(keeper.draft.files[0]).toMatchObject({ image_type: "infrared", name: "field.jpg" });
});

test("says why the server does not take the pictures", async () => {
  const full = new ApiError(503, "storage_full", "The server has no space for more pictures right now.");
  calls.upload.mockRejectedValue(full);
  const keeper = new DraftKeeper(`farmer-${farmer}`, emptyDraft("new"));
  await keeper.add(photo(), "photo");
  await vi.waitFor(() => expect(keeper.live).toMatchObject({ waiting: true, reason: full.message }));   // goes on trying
  expect(keeper.draft.files[0].error).toBeUndefined();
  keeper.stop();

  calls.upload.mockReset().mockRejectedValue(new ApiError(429, "too_many_files", "You have too many unsent photos."));
  const other = new DraftKeeper(`farmer-${farmer}`, emptyDraft("other"));
  await other.add(photo(), "photo");
  await vi.waitFor(() => expect(other.draft.files[0].error).toBe("You have too many unsent photos."));   // trying again would not help
  expect(calls.upload).toHaveBeenCalledTimes(1);
  other.stop();
});
