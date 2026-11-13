import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ApiError, apiFetch, downloadFile } from "@/api/client";
import { Icon } from "@/components/common/primitives";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useApp } from "@/context/AppContext";

interface SendFinding { code: string; count: number; text: string }
interface SendCheck { ready: boolean; findings: SendFinding[]; clean_copy_fixes: string[]; needs_the_lawyer: string[] }

const path = (documentId: string, what: "send-check" | "send-copy", versionId?: string) =>
  `/api/documents/${encodeURIComponent(documentId)}/${what}${versionId ? `?version_id=${encodeURIComponent(versionId)}` : ""}`;

/**
 * Before a Word document leaves the firm: what in the file the other side should not see (tracked changes, comments,
 * hidden text, people in the properties, unfilled placeholders) and a clean copy to send. The DMS version is not
 * changed; the clean copy is a download, recorded in the audit trail.
 */
export function PrepareToSend({ documentId, title, versionId }: { documentId: string; title: string; versionId?: string }) {
  const { toast } = useApp();
  const [open, setOpen] = useState(false);
  const check = useQuery({
    queryKey: ["send-check", documentId, versionId ?? "current"],
    queryFn: () => apiFetch<SendCheck>(path(documentId, "send-check", versionId)),
    enabled: open,
    staleTime: 0,
  });
  const fixes = new Set(check.data?.clean_copy_fixes ?? []);
  const save = (what: "send-check" | "send-copy") =>
    void downloadFile(what === "send-copy" ? path(documentId, "send-copy", versionId)
                                            : `/api/documents/${encodeURIComponent(documentId)}/download${versionId ? `?version_id=${encodeURIComponent(versionId)}` : ""}`,
                      `${title}.docx`)
      .then(() => setOpen(false))
      .catch((err) => toast(err instanceof Error ? err.message : "The download failed"));

  return (
    <>
      <Button type="button" variant="outline" size="sm" onClick={() => setOpen(true)} data-testid="document-prepare-send"
        title="Check what the other side would see, and download a clean copy">
        <Icon name="outgoing_mail" style={{ fontSize: 16 }} /> Prepare to send
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-lg" data-testid="prepare-send-dialog">
          <DialogHeader>
            <DialogTitle>Before “{title}” leaves the firm</DialogTitle>
            <DialogDescription>What is in the file besides the text you see. A clean copy removes what it can; the DMS version stays as it is.</DialogDescription>
          </DialogHeader>
          {check.isLoading && <p className="text-sm text-muted-foreground">Checking the file…</p>}
          {check.isError && (
            <p className="text-sm text-muted-foreground" data-testid="send-not-word">
              {check.error instanceof ApiError && check.error.status === 422
                ? "This check reads Word files; this document is another kind of file."
                : "The file could not be checked."}
            </p>
          )}
          {check.data && (check.data.ready
            ? <p className="text-sm" data-testid="send-ready">Nothing found: the file is ready to send.</p>
            : (
              <ul className="space-y-2 text-sm" data-testid="send-findings">
                {check.data.findings.map((f) => (
                  <li key={f.code} className="flex gap-2" data-code={f.code}>
                    <Icon name={fixes.has(f.code) ? "cleaning_services" : "edit_note"} style={{ fontSize: 18 }} />
                    <span>{f.text} <span className="text-muted-foreground">{fixes.has(f.code) ? "The clean copy removes this." : "Fill this in before sending."}</span></span>
                  </li>
                ))}
              </ul>
            ))}
          <div className="flex flex-wrap justify-end gap-2 pt-2">
            <Button variant="outline" onClick={() => save("send-check")} data-testid="send-as-is">Download as it is</Button>
            <Button disabled={!check.data} onClick={() => save("send-copy")} data-testid="send-clean">Download clean copy</Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
