import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { ThemeProvider } from "@/lib/theme";
import { WordApp } from "./WordApp";
import "@fontsource-variable/manrope";
import "@fontsource/dm-serif-display/400.css";
import "@fontsource/ibm-plex-mono/400.css";
import "@fontsource-variable/material-symbols-outlined/wght.css";
import "@/index.css";
import "@/App.css";

/* eslint-disable @typescript-eslint/no-explicit-any */
declare const Office: any;

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 30_000, refetchOnWindowFocus: false, retry: (count, err) => !(err instanceof ApiError && err.status < 500) && count < 2 },
  },
});

const showIcons = () => document.documentElement.classList.add("icons-ready");
void document.fonts.load('24px "Material Symbols Outlined Variable"').then(showIcons, showIcons);
setTimeout(showIcons, 3000);

function render(inWord: boolean) {
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <ThemeProvider>
        <QueryClientProvider client={queryClient}>
          {/* The pane has no address bar; links inside answers are handled by the pane itself. */}
          <MemoryRouter>
            <WordApp inWord={inWord} />
          </MemoryRouter>
        </QueryClientProvider>
      </ThemeProvider>
    </StrictMode>,
  );
}

// Inside Word, Office.js says so; anywhere else (or if Microsoft's script could not load) the browser stand-in is used.
if (typeof Office !== "undefined" && Office.onReady) {
  let done = false;
  Office.onReady((info: any) => {
    if (done) return;
    done = true;
    render(info?.host === Office.HostType?.Word);
  });
  setTimeout(() => {
    if (!done) {
      done = true;
      render(false);
    }
  }, 3000);
} else {
  render(false);
}
