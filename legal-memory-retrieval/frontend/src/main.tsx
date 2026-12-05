import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "@/App";
import { ApiError, CHANGED_EVENT } from "@/api/client";
import { ATTENTION_KEYS } from "@/api/feed";
import { StepUpPrompt } from "@/components/common/StepUpPrompt";
import { AppProvider } from "@/context/AppContext";
import { ThemeProvider } from "@/lib/theme";
import "@/layers.css"; // first: declares the cascade-layer order
import "@astryxdesign/core/reset.css";
import "@astryxdesign/core/astryx.css";
import "@fontsource-variable/material-symbols-outlined/wght.css";
import { AstryxTheme } from "@/lib/astryx";
import "@/index.css";
import "@/App.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      refetchOnWindowFocus: false,
      // Client errors (401/403/404) won't change on retry.
      retry: (count, err) => !(err instanceof ApiError && err.status < 500) && count < 2,
    },
  },
});

// The bell, the count beside Updates and Home's "needs you" refresh after any change, wherever it was made.
let refreshTimer: number | undefined;
window.addEventListener(CHANGED_EVENT, () => {
  window.clearTimeout(refreshTimer);
  refreshTimer = window.setTimeout(() => {
    void queryClient.invalidateQueries({ predicate: (q) => q.queryKey.some((k) => typeof k === "string" && ATTENTION_KEYS.includes(k)) });
  }, 400);
});

// Icons are font ligatures: keep them hidden until the icon font is ready (no flash of icon names).
const showIcons = () => document.documentElement.classList.add("icons-ready");
void document.fonts.load('24px "Material Symbols Outlined Variable"').then(showIcons, showIcons);
setTimeout(showIcons, 3000);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider>
      <AstryxTheme>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter basename="/ui">
          <AppProvider>
            <App />
            <StepUpPrompt />
          </AppProvider>
        </BrowserRouter>
      </QueryClientProvider>
      </AstryxTheme>
    </ThemeProvider>
  </StrictMode>,
);
