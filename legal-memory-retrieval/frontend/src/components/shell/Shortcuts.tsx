/** Keyboard navigation: G then a letter to go, N to create, ? for the list. Never while typing. */
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { useSurface } from "@/api/surface";

// [key, path, name, needs MatterOps]
const ALL_GO: [string, string, string, boolean][] = [
  ["h", "/", "Home", false], ["m", "/matters", "Matters", false], ["c", "/clients", "Clients", false], ["t", "/time", "Time", true],
  ["i", "/inbox", "Inbox", false], ["b", "/billing", "Billing", true], ["p", "/payments", "Payments", true],
  ["d", "/documents", "Documents", false],
];

export function Shortcuts() {
  const navigate = useNavigate();
  const { matter_ops: ops } = useSurface();
  const [help, setHelp] = useState(false);
  // Time, Billing and Payments are MatterOps pages: without it their keys would lead nowhere.
  const GO = ALL_GO.filter((x) => ops || !x[3]);
  const g = useRef(0);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (e.metaKey || e.ctrlKey || e.altKey || el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.closest("[role=dialog]")) return;
      const k = e.key.toLowerCase();
      if (e.key === "?") return setHelp(true);
      if (Date.now() - g.current < 1200) {
        const hit = ALL_GO.find((x) => x[0] === k && (ops || !x[3]));
        g.current = 0;
        if (hit) { e.preventDefault(); navigate(hit[1]); }
        return;
      }
      if (k === "g") g.current = Date.now();
      else if (k === "n" && ops) { e.preventDefault(); navigate("/ops/new"); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate, ops]);
  return (
    <Dialog open={help} onOpenChange={setHelp}>
      <DialogContent className="max-w-sm">
        <DialogTitle>Keyboard shortcuts</DialogTitle>
        <DialogDescription>These work when you are not typing.</DialogDescription>
        <dl className="grid grid-cols-[1fr_auto] gap-y-1.5 text-sm">
          {[["Search and commands", "⌘K / Ctrl K"], ...(ops ? [["Open a matter", "N"]] : []), ...GO.map((x) => [`Go to ${x[2]}`, `G then ${x[0].toUpperCase()}`]), ["This list", "?"]].map(([a, b]) => (
            <div key={a} className="contents"><dt>{a}</dt><dd className="font-mono-id text-xs text-muted-foreground">{b}</dd></div>
          ))}
        </dl>
      </DialogContent>
    </Dialog>
  );
}
