/**
 * Streams an OpenUI Lang program (a server-rendered card or the partner assistant's answer) and renders it with the
 * MatterOps library. Every action the program offers is confirmed by the person and then performed through the same
 * permission-checked API the static screens use — the generated UI can propose, never act on its own.
 */
import { Renderer } from "@openuidev/react-lang";
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { firmError } from "@/api/firm";
import { convertPending, draftInvoice, invoiceAction, openDraft, streamOps, type StreamEvent } from "@/api/ops";
import { opsLibrary } from "./library";

type Pending = { op: string; target: string; label: string; extra?: Record<string, unknown> };

const NEEDS_CONFIRM = new Set(["open_draft", "submit_invoice", "approve_invoice", "record_payment", "convert_pending", "draft_invoice"]);

/** What a generated view's buttons do: navigate, or (after the person confirms) call the normal API. */
export function useOpsActions() {
  const [confirm, setConfirm] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();

  const perform = useCallback(async (p: Pending) => {
    setBusy(true);
    try {
      switch (p.op) {
        case "open_draft": {
          const r = await openDraft(p.target);
          if (r.status === "awaiting_conflict_clearance") toast.message(r.message ?? "Waiting for conflict clearance");
          else toast.success(`Opened ${r.matter_code}`);
          if (r.matter_id) navigate(`/matters/${encodeURIComponent(r.matter_id)}`);
          break;
        }
        case "submit_invoice": await invoiceAction(p.target, "submit"); toast.success("Sent for review"); break;
        case "approve_invoice": await invoiceAction(p.target, "approve"); toast.success("Approved"); break;
        case "record_payment": navigate(`/billing/invoices/${encodeURIComponent(p.target)}?pay=1`); break;
        case "draft_invoice": {
          const inv = await draftInvoice(p.target);
          navigate(`/billing/invoices/${encodeURIComponent(inv.invoice_id)}`);
          break;
        }
        case "convert_pending": {
          const r = await convertPending(p.target, String(p.extra?.matter ?? ""));
          toast.success(`${r.hours_moved} h moved to ${r.matter_code}`);
          break;
        }
        default: break;
      }
    } catch (err) {
      toast.error(firmError(err));
    } finally {
      setBusy(false);
      setConfirm(null);
    }
  }, [navigate]);

  const onAction = useCallback((event: { type: string; params: Record<string, unknown>; humanFriendlyMessage: string }) => {
    if (event.type !== "precentis") return;
    const op = String(event.params.op ?? "");
    const target = String(event.params.target ?? "");
    const label = String(event.params.label ?? event.humanFriendlyMessage ?? op);
    const go = (to: string) => navigate(to);
    if (op === "view_matter") return go(`/matters/${encodeURIComponent(target)}`);
    if (op === "view_client") return go(`/clients/${encodeURIComponent(target)}`);
    if (op === "view_invoice") return go(`/billing/invoices/${encodeURIComponent(target)}`);
    if (op === "ask_memory") return go(`/ask?q=${encodeURIComponent("Previous work for this client")}&client=${encodeURIComponent(target)}`);
    if (op === "open_link") return target.startsWith("/") && !target.startsWith("//") ? go(target) : undefined;   // in-app paths only
    if (NEEDS_CONFIRM.has(op)) setConfirm({ op, target, label, extra: event.params });
  }, [navigate]);

  const confirmBar = confirm ? (
    <div role="dialog" aria-label="Confirm" className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-container)] border border-[var(--color-accent)] bg-[var(--color-accent-muted)] p-3 text-sm">
      <span>{confirm.label}? This is recorded in your name.</span>
      <span className="flex gap-2">
        <button className="rounded-md border border-border bg-card px-3 py-1.5" onClick={() => setConfirm(null)} disabled={busy}>Cancel</button>
        <button data-testid="ops-confirm" className="rounded-md bg-primary px-3 py-1.5 font-semibold text-primary-foreground"
                onClick={() => void perform(confirm)} disabled={busy}>{busy ? "Working…" : "Confirm"}</button>
      </span>
    </div>
  ) : null;
  return { onAction, confirmBar };
}

/** A finished OpenUI program (a card the server rendered, or a view the Assistant laid out), with working buttons. */
export function OpenUIView({ program, title, source, testId }: { program: string; title?: string; source?: string; testId?: string }) {
  const { onAction, confirmBar } = useOpsActions();
  return (
    <figure data-testid={testId ?? "openui-view"} data-source={source} className="my-3 space-y-2">
      {title && <figcaption className="text-[12px] font-medium text-[var(--color-text-secondary)]">{title}{source === "records" ? " · live from the firm's records" : ""}</figcaption>}
      <Renderer response={program} library={opsLibrary} isStreaming={false} onAction={onAction as never} />
      {confirmBar}
    </figure>
  );
}

export function OpsCanvas({ path, question, onDone, testId }: { path?: string; question?: string; onDone?: (method?: string) => void; testId?: string }) {
  const [text, setText] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tools, setTools] = useState<string[]>([]);
  const { onAction, confirmBar } = useOpsActions();
  const buf = useRef("");

  useEffect(() => {
    if (!path && !question) return;
    const ctrl = new AbortController();
    buf.current = "";
    setText("");
    setError(null);
    setTools([]);
    setStreaming(true);
    const target = question !== undefined ? "/api/ops/assistant/ask" : path!;
    void streamOps(target, (e: StreamEvent) => {
      if (e.type === "delta" && e.text) {
        buf.current += e.text;
        setText(buf.current);
      } else if (e.type === "reset") {
        buf.current = "";
        setText("");
      } else if (e.type === "tool" && e.name) {
        setTools((t) => [...t, e.name!]);
      } else if (e.type === "error") {
        setError(e.message || "Something went wrong");
      } else if (e.type === "done") {
        onDone?.(e.method);
      }
    }, question !== undefined ? { question } : undefined, ctrl.signal)
      .catch((err) => { if (!ctrl.signal.aborted) setError(String(err)); })
      .finally(() => { if (!ctrl.signal.aborted) setStreaming(false); });
    return () => ctrl.abort();
  }, [path, question]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div data-testid={testId ?? "ops-canvas"} className="space-y-2">
      {tools.length > 0 && (
        <div className="text-xs text-muted-foreground">Looked at: {Array.from(new Set(tools)).map((t) => t.replace(/_/g, " ")).join(", ")}</div>
      )}
      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      {!text && streaming && <div className="h-24 animate-pulse rounded-lg bg-secondary/60" />}
      {text && <Renderer response={text} library={opsLibrary} isStreaming={streaming} onAction={onAction as never} />}
      {confirmBar}
    </div>
  );
}
