import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { ApiError } from "../shared/api";
import { SessionProvider } from "../shared/session";
import { SafetyNet, ToastProvider } from "../shared/ui";
import "../styles/index.css";
import "../styles/officer.css";
import { App } from "./app";

const queries = new QueryClient({
  defaultOptions: { queries: { retry: (count, error) => count < 2 && (!(error instanceof ApiError) || error.temporary), staleTime: 3000, networkMode: "always" } },
});

createRoot(document.getElementById("root")!).render(
  <SafetyNet><QueryClientProvider client={queries}>
    <BrowserRouter basename="/officer">
      <ToastProvider>
        <SessionProvider area="officer"><App /></SessionProvider>
      </ToastProvider>
    </BrowserRouter>
  </QueryClientProvider></SafetyNet>,
);
