import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { api, ApiError, setAccount, setRefresh } from "../shared/api";
import { SessionProvider } from "../shared/session";
import type { FarmerInfo } from "../shared/types";
import { SafetyNet, ToastProvider } from "../shared/ui";
import "../styles/index.css";
import "../styles/farmer.css";
import { App } from "./app";
import { closeAll } from "./drafts";

const queries = new QueryClient({
  defaultOptions: {
    queries: { retry: (count, error) => count < 2 && (!(error instanceof ApiError) || error.temporary), staleTime: 5000, networkMode: "always" },
    mutations: { networkMode: "always" },
  },
});

setRefresh(() => queries.refetchQueries({ type: "active" }));

/** Stops sending and removes the saved answers. Drafts stay: they belong to one farmer and wait for their next login. */
async function forgetPhone() {
  closeAll();
  setAccount(null);
  const worker = navigator.serviceWorker?.controller;
  if (worker) await new Promise<void>((done) => {
    const channel = new MessageChannel();
    channel.port1.onmessage = () => done();
    setTimeout(done, 1500);
    worker.postMessage("forget", [channel.port2]);
  });
  await window.caches?.delete("data");
}

const LAST = "cropshield-farmer";
/** A phone is often shared in a family: nothing of the last farmer may be mixed with the next one. */
async function welcome(farmer: FarmerInfo) {
  let last: string | null = null;
  try { last = localStorage.getItem(LAST); localStorage.setItem(LAST, farmer.id); } catch { /* not allowed in this browser */ }
  if (last !== farmer.id) await forgetPhone();
  setAccount(farmer.id);
  void saveForLater();
}

/** Loads the pages needed in the field once, so that the app also opens there without internet. */
async function saveForLater() {
  if (!import.meta.env.PROD || !("serviceWorker" in navigator)) return;
  await navigator.serviceWorker.ready;
  if (!navigator.serviceWorker.controller) await new Promise((r) => navigator.serviceWorker.addEventListener("controllerchange", r, { once: true }));
  for (const path of ["/farmer/me", "/public/options", "/farmer/home", "/farmer/claims"]) await api(path).catch(() => undefined);
}

createRoot(document.getElementById("root")!).render(
  <SafetyNet><QueryClientProvider client={queries}>
    <BrowserRouter>
      <ToastProvider>
        <SessionProvider area="farmer" onUser={welcome} onSignOut={forgetPhone}><App /></SessionProvider>
      </ToastProvider>
    </BrowserRouter>
  </QueryClientProvider></SafetyNet>,
);

if (import.meta.env.PROD && "serviceWorker" in navigator) window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js"));
