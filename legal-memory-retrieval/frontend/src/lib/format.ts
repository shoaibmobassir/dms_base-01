// One way to show dates across the app: "25 Aug 2026" (and "25 Aug 2026, 14:02").
// ISO strings stay in exports and tooltips.

function parse(value: string): Date {
  // A bare date ("2026-08-25") is a calendar day, not midnight UTC.
  return /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(`${value}T00:00:00`) : new Date(value);
}

/** Today as YYYY-MM-DD on the viewer's own calendar (the UTC date is yesterday for hours each morning in India). */
export function todayISO(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** One way to write a version everywhere: "v2" (a firm's own label, such as "Final", wins when it has one). */
export function versionText(v: { version_number?: number | null; version_label?: string | null }): string {
  if (v.version_label && !/^v?\d+(\.\d+)*$/i.test(v.version_label.trim())) return v.version_label;
  return v.version_number != null ? `v${v.version_number}` : v.version_label ?? "—";
}

/** A document's class for people: "Uploaded" is the default for a file nobody has classified yet, not a class. */
export function classText(t?: string | null): string {
  if (!t || /^uploaded$/i.test(t.trim())) return "Not classified yet";
  return t;
}

/** A version's state in a lawyer's words ("developing" is the system's word for a draft being worked on). */
export function versionStateText(state?: string | null): string | null {
  if (!state) return null;
  const words: Record<string, string> = { developing: "being worked on", draft: "draft", final: "final", executed: "executed", official: "official", superseded: "replaced by a later version" };
  return words[state.toLowerCase()] ?? state.toLowerCase();
}

/** A due date before today (the firm's day): open and missed. */
export function isOverdue(iso?: string | null): boolean {
  return !!iso && iso.slice(0, 10) < todayISO();
}

export function formatDate(value?: string | null, fallback = "—"): string {
  if (!value) return fallback;
  const d = parse(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function formatDateTime(value?: string | null, fallback = "—"): string {
  if (!value) return fallback;
  const d = parse(value);
  if (Number.isNaN(d.getTime())) return value;
  return `${formatDate(value)}, ${d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`;
}

/** "in 3 days", "today", "2 days ago" — relative to the viewer's clock. */
export function dueLabel(iso: string) {
  const due = new Date(`${iso.slice(0, 10)}T00:00:00`);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const days = Math.round((due.getTime() - today.getTime()) / 86_400_000);
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  if (days === -1) return "yesterday";
  return days > 0 ? `in ${days} days` : `${-days} days ago`;
}
