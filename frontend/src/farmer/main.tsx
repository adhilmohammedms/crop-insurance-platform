import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { ApiError } from "../shared/api";
import { SessionProvider } from "../shared/session";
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

async function forgetPhone() {
  closeAll();
  navigator.serviceWorker?.controller?.postMessage("forget");
  await window.caches?.delete("data");
}


createRoot(document.getElementById("root")!).render(
  <SafetyNet><QueryClientProvider client={queries}>
    <BrowserRouter>
      <ToastProvider>
        <SessionProvider area="farmer" onSignOut={forgetPhone}><App /></SessionProvider>
      </ToastProvider>
    </BrowserRouter>
  </QueryClientProvider></SafetyNet>,
);

if (import.meta.env.PROD && "serviceWorker" in navigator) window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js"));
