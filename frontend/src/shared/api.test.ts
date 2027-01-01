import { expect, test, vi } from "vitest";
import { api, savedAnswers, setRefresh } from "./api";

test("saved answers stay marked until each of them was asked for again", async () => {
  let server = false;
  const clock = vi.spyOn(Date, "now").mockReturnValue(1_800_000_000_000);   // everything in the same millisecond, as on a fast computer
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { headers: server ? {} : { "x-crop-saved": "1" } })));
  await Promise.all([api("/farmer/home"), api("/farmer/claims"), api("/farmer/notifications")]);
  expect(savedAnswers.now()).toBe(true);

  server = true;                                                  // the server is back, but only one part asks it
  let done = () => {};
  const refresh = vi.fn(() => new Promise<void>((r) => { done = r; }));   // home is on the screen, the claims are not
  setRefresh(refresh);
  await api("/farmer/notifications");
  expect(savedAnswers.now()).toBe(true);
  expect(refresh).toHaveBeenCalledTimes(1);
  await api("/farmer/home");
  expect(refresh).toHaveBeenCalledTimes(1);
  expect(savedAnswers.now()).toBe(true);
  await new Promise((r) => setTimeout(r, 5));
  done();
  await vi.waitFor(() => expect(savedAnswers.now()).toBe(false));

  server = false;
  await api("/farmer/home");
  expect(savedAnswers.now()).toBe(true);
  server = true;
  await api("/farmer/home");
  expect(savedAnswers.now()).toBe(false);
  clock.mockRestore();
  vi.unstubAllGlobals();
});
