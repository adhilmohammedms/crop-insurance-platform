import "fake-indexeddb/auto";
import { beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "../shared/api";
import { closeAll, DraftKeeper, emptyDraft, forget, openDraft } from "./drafts";

const calls = vi.hoisted(() => ({ api: vi.fn(), upload: vi.fn() }));
vi.mock("../shared/api", async (original) => ({ ...(await original<typeof import("../shared/api")>()), ...calls }));

const offline = () => new ApiError(0, "offline", "No internet connection.");
const photo = () => new File([new Uint8Array(20)], "field.jpg", { type: "image/jpeg" });
const settle = () => vi.waitFor(() => undefined);
let farmer = 0;
beforeEach(() => {
  farmer += 1;
  closeAll();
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
  forget(keeper);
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
