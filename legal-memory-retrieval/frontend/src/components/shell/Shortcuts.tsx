/** Keyboard navigation: G then a letter to go, N to create, ? for the list. Never while typing. */
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { useSurface } from "@/api/surface";

const GO: [string, string, string][] = [
  ["h", "/", "Home"], ["m", "/matters", "Matters"], ["c", "/clients", "Clients"], ["t", "/time", "Time"],
  ["i", "/inbox", "Inbox"], ["b", "/billing", "Billing"], ["p", "/payments", "Payments"], ["d", "/documents", "Documents"],
];

export function Shortcuts() {
  const navigate = useNavigate();
  const { matter_ops: ops } = useSurface();
  const [help, setHelp] = useState(false);
  const g = useRef(0);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (e.metaKey || e.ctrlKey || e.altKey || el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.closest("[role=dialog]")) return;
      const k = e.key.toLowerCase();
      if (e.key === "?") return setHelp(true);
      if (Date.now() - g.current < 1200) {
        const hit = GO.find((x) => x[0] === k);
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
          {[["Search and commands", "⌘K / Ctrl K"], ["Open a matter", "N"], ...GO.map((x) => [`Go to ${x[2]}`, `G then ${x[0].toUpperCase()}`]), ["This list", "?"]].map(([a, b]) => (
            <div key={a} className="contents"><dt>{a}</dt><dd className="font-mono-id text-xs text-muted-foreground">{b}</dd></div>
          ))}
        </dl>
      </DialogContent>
    </Dialog>
  );
}
