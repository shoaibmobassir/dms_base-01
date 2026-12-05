import { useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { AppShell as AstryxAppShell } from "@astryxdesign/core/AppShell";
import { Toaster } from "@/components/ui/sonner";
import { Sidebar } from "@/components/shell/Sidebar";
import { Topbar } from "@/components/shell/Topbar";
import { Shortcuts } from "@/components/shell/Shortcuts";
import { CommandPalette } from "@/components/shell/CommandPalette";
import { UploadTray } from "@/components/shell/UploadTray";
import { ConfirmProvider } from "@/components/common/Confirm";
import { InspectorProvider } from "@/components/common/Inspector";
import { ErrorState } from "@/components/common/primitives";
import { cn } from "@/lib/utils";
import { useApp } from "@/context/AppContext";
import { Centered, SetPassword, SignIn } from "@/components/shell/SignIn";
import { OAuthConsentPage } from "@/pages/OAuthConsentPage";
import { useLiveEvents } from "@/api/firm";

export function AppShell({ children }: { children: ReactNode }) {
  const { boot } = useApp();
  // An emailed link to set a password works before anyone is signed in.
  if (window.location.pathname.replace(/\/+$/, "").endsWith("/set-password")) return <SetPassword />;
  // Supabase Auth redirects here before a Precentis session exists. Do not send the person through firm sign-in.
  if (window.location.pathname.replace(/\/+$/, "").endsWith("/oauth/consent")) return <OAuthConsentPage />;
  if (boot.phase === "loading") return <Centered><p className="text-sm text-muted-foreground">Connecting to the firm…</p></Centered>;
  if (boot.phase === "error") return <BootError message={boot.message} />;
  if (boot.phase === "needs-key") return <SignIn error={boot.error} />;
  return <Shell>{children}</Shell>;
}

/** Follows the firm's live updates while signed in (refreshes what other people change). */
function LiveUpdates() {
  useLiveEvents();
  return null;
}

/** Pages that own the full height (their own panes scroll): document viewer, workbench, Assistant, Ask the Firm. */
function isFillFrame(pathname: string) {
  return (
    /^\/documents\/[^/]+/.test(pathname) ||
    pathname.startsWith("/work/") ||
    pathname === "/chat" ||
    pathname.startsWith("/chat/") ||
    pathname === "/ask" ||
    pathname.startsWith("/ask/")
  );
}

function Shell({ children }: { children: ReactNode }) {
  const [cmdOpen, setCmdOpen] = useState(false);
  const { pathname } = useLocation();
  // Remount per section, not per URL: moving within a section keeps state.
  const section = pathname.split("/")[1] ?? "";
  const fillFrame = isFillFrame(pathname);

  return (
    <InspectorProvider>
      <ConfirmProvider>
        <AstryxAppShell
          variant="surface"
          sideNav={<Sidebar />}
        >
          <div className="flex h-full min-h-0 flex-col">
            <header className="sticky top-0 z-20 flex h-12 shrink-0 items-center border-b border-border bg-[var(--color-background-body)] px-4 md:px-6">
              <Topbar onOpenCommand={() => setCmdOpen(true)} />
            </header>
            <div id="main" tabIndex={-1} key={section}
              className={cn("min-h-0 flex-1 outline-none", fillFrame ? "flex flex-col overflow-hidden" : "overflow-y-auto")}>
              {fillFrame ? children : <div className="mx-auto w-full max-w-[1240px] px-4 py-5 md:px-8 md:py-7">{children}</div>}
            </div>
          </div>
        </AstryxAppShell>
        <LiveUpdates />
        <Shortcuts />
        <CommandPalette open={cmdOpen} setOpen={setCmdOpen} />
        <UploadTray />
        <Toaster position="bottom-right" offset={{ bottom: "calc(var(--upload-tray-h, 0px) + 24px)" }} mobileOffset={{ bottom: "calc(var(--upload-tray-h, 0px) + 80px)" }} />
      </ConfirmProvider>
    </InspectorProvider>
  );
}

function BootError({ message }: { message: string }) {
  const { retryBoot } = useApp();
  return (
    <Centered>
      <main className="w-full max-w-lg">
        <h1 className="sr-only">Precentis could not start</h1>
        <ErrorState title="Precentis could not reach the firm's server"
          description="Check your connection and try again. If it keeps happening, tell your administrator."
          details={message} onRetry={retryBoot} />
      </main>
    </Centered>
  );
}

