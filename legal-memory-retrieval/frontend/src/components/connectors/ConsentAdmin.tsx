import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { microsoftConsentUrl, recordGoogleTrusted, useConsent, type Consent } from "@/api/connectors";
import { Icon, SectionLabel } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

function Status({ c }: { c: Consent }) {
  const map = {
    granted: ["Approved", "text-success", "verified"],
    refused: ["Refused", "text-destructive", "block"],
    requested: ["Waiting for the administrator", "text-muted-foreground", "hourglass_empty"],
    not_requested: ["Not approved yet", "text-muted-foreground", "radio_button_unchecked"],
  } as const;
  const [label, tone, icon] = map[c.status];
  return (
    <span className={cn("inline-flex items-center gap-1 text-sm", tone)} data-testid={`consent-${c.status}`}>
      <Icon name={icon} style={{ fontSize: 16 }} /> {label}
      {c.status === "granted" && c.decided_at && <span className="text-muted-foreground"> · {formatDateTime(c.decided_at)}{c.tenant_id ? ` · ${c.tenant_id}` : ""}</span>}
    </span>
  );
}

/**
 * Admin → Integrations: the one approval the firm's IT administrator gives before anyone can connect a mailbox.
 * Microsoft: a link the Microsoft 365 administrator opens once; it comes back here with the answer.
 * Google: approved in the Google Admin console; recorded here by hand, with who and when.
 */
export function MailboxConsent() {
  const { toast } = useApp();
  const queryClient = useQueryClient();
  const consent = useConsent();
  const [domain, setDomain] = useState("");
  const [copied, setCopied] = useState<string | null>(null);
  const data = consent.data;
  const askMicrosoft = async () => {
    try {
      const { url } = await microsoftConsentUrl();
      setCopied(url);
      void navigator.clipboard?.writeText(url).catch(() => undefined);
      toast("Approval link copied. Send it to your Microsoft 365 administrator, or open it if that is you.");
    } catch (err) {
      toast(err instanceof Error ? err.message : "The link could not be made");
    }
  };
  return (
    <section className="space-y-4 rounded-lg border border-border p-4" data-testid="mailbox-consent">
      <div>
        <SectionLabel>Microsoft 365 and Google Workspace</SectionLabel>
        <p className="text-sm text-muted-foreground">
          Before people connect their mailboxes, the firm's IT administrator approves the app once for everyone. Precentis asks to read
          mail in folders people choose and to mark messages it filed; it never sends or deletes mail.
        </p>
        {data && !data.nango_ready && (
          <p className="mt-2 text-sm text-warning-ink">The mailbox connection service is not set up on this server yet. The person who runs the server sets it up with the connection service's address and key (settings NANGO_URL and NANGO_SECRET_KEY).</p>
        )}
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-2 rounded-md border border-border p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium">Microsoft 365</span>
            {data && <Status c={data.microsoft} />}
          </div>
          <ol className="list-decimal space-y-1 pl-5 text-xs text-muted-foreground">
            <li>Make the approval link below.</li>
            <li>A Global or Privileged Role administrator opens it and accepts.</li>
            <li>Microsoft sends them back here and this card says “Approved”.</li>
          </ol>
          <Button size="sm" variant="outline" onClick={() => void askMicrosoft()} disabled={!data?.microsoft_ready} data-testid="consent-microsoft">
            Make the approval link
          </Button>
          {!data?.microsoft_ready && data && <p className="text-xs text-muted-foreground">The firm's Microsoft app is not entered on this server yet. The person who runs the server sets it up (settings MICROSOFT_CLIENT_ID and MICROSOFT_CONSENT_REDIRECT_URI).</p>}
          {copied && (
            <a href={copied} target="_blank" rel="noreferrer" className="block break-all text-xs text-wine hover:underline">
              {copied}
            </a>
          )}
        </div>
        <div className="space-y-2 rounded-md border border-border p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium">Google Workspace</span>
            {data && <Status c={data.google} />}
          </div>
          <ol className="list-decimal space-y-1 pl-5 text-xs text-muted-foreground">
            <li>In the Google Admin console: Security → Access and data control → API controls → App access control.</li>
            <li>Add the firm's app (its OAuth client id) and mark it Trusted.</li>
            <li>Record it here, with the firm's Workspace domain.</li>
          </ol>
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              void recordGoogleTrusted(domain).then(
                () => { toast("Recorded"); setDomain(""); void queryClient.invalidateQueries({ predicate: (q) => q.queryKey.includes("connectors") }); },
                (err) => toast(err instanceof Error ? err.message : "Not recorded"),
              );
            }}
          >
            <Input value={domain} onChange={(e) => setDomain(e.target.value)} placeholder="firm.example" className="h-9" aria-label="Workspace domain" />
            <Button size="sm" variant="outline" type="submit" disabled={!domain.trim()}>Record</Button>
          </form>
        </div>
      </div>
    </section>
  );
}
