import { useState } from "react";
import { authHeaders } from "@/api/client";
import { getReport, reportUrl, type AccessReport as Report } from "@/api/walls";
import { SectionLabel } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";
import { formatDate } from "@/lib/format";

/** Who touched this matter between two dates, and who was turned away (plan 21, S11c). Downloadable as a spreadsheet. */
export function AccessReport({ matterId }: { matterId: string }) {
  const { toast } = useApp();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [data, setData] = useState<Report | null>(null);
  const [busy, setBusy] = useState(false);

  const load = async () => {
    setBusy(true);
    try {
      setData(await getReport(matterId, from, to));
    } catch (err) {
      toast(err instanceof Error ? err.message : "The report could not be made");
    } finally {
      setBusy(false);
    }
  };
  const download = async () => {
    try {
      const res = await fetch(reportUrl(matterId, from, to, "csv"), { headers: authHeaders(), credentials: "same-origin" });
      if (!res.ok) throw new Error("The report could not be downloaded");
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = `access-report-${matterId}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast(err instanceof Error ? err.message : "The report could not be downloaded");
    }
  };

  return (
    <section data-testid="access-report">
      <SectionLabel>Access report</SectionLabel>
      <p className="mb-2 text-xs text-muted-foreground">Who opened, downloaded or changed anything on this matter, and who was turned away. Making a report is itself recorded.</p>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <label className="flex items-center gap-1.5">From <Input type="date" className="h-9 w-40" value={from} onChange={(e) => setFrom(e.target.value)} data-testid="access-report-from" /></label>
        <label className="flex items-center gap-1.5">to <Input type="date" className="h-9 w-40" value={to} onChange={(e) => setTo(e.target.value)} data-testid="access-report-to" /></label>
        <Button size="sm" variant="outline" disabled={busy} onClick={() => void load()} data-testid="access-report-run">Show</Button>
        {data && <Button size="sm" variant="ghost" onClick={() => void download()} data-testid="access-report-csv">Download as a spreadsheet</Button>}
      </div>
      {data && (data.people.length === 0 ? (
        <p className="mt-3 text-sm text-muted-foreground" data-testid="access-report-empty">Nothing recorded in these dates.</p>
      ) : (
        <table className="mt-3 w-full text-sm" data-testid="access-report-people">
          <thead className="text-left text-xs text-muted-foreground">
            <tr><th className="py-1.5">Person</th><th>Viewed</th><th>Downloaded</th><th>Changed</th><th>Turned away</th><th>Documents</th><th>Last</th></tr>
          </thead>
          <tbody className="divide-y divide-border">
            {data.people.map((p) => (
              <tr key={p.member_id ?? "none"}>
                <td className="py-1.5">{p.name ?? p.member_id ?? "Not signed in"}{p.role ? <span className="text-xs text-muted-foreground"> · {p.role}</span> : null}</td>
                <td>{p.views}</td><td>{p.downloads}</td><td>{p.changes}</td>
                <td className={p.denied ? "text-destructive" : undefined}>{p.denied}</td>
                <td>{p.documents}</td><td className="text-muted-foreground">{formatDate(p.last_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ))}
    </section>
  );
}
