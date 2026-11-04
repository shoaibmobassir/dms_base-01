import { useState } from "react";
import { apiFetch, ApiError } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { toast } from "@/components/ui/sonner";

const MAX = 2 * 1024 * 1024;

/** Tell the firm's support what went wrong, from the page you are on (plan 38, R8.5). */
export function FeedbackDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [shot, setShot] = useState<{ name: string; data: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const pick = (file: File | undefined) => {
    setError(null);
    if (!file) return setShot(null);
    if (!["image/png", "image/jpeg"].includes(file.type)) return setError("Attach a PNG or JPEG image.");
    if (file.size > MAX) return setError("The image is larger than 2 MB.");
    const reader = new FileReader();
    reader.onload = () => setShot({ name: file.name, data: String(reader.result) });
    reader.readAsDataURL(file);
  };

  const send = async () => {
    setBusy(true);
    setError(null);
    try {
      const out = await apiFetch<{ message: string }>("/api/feedback", {
        method: "POST",
        body: JSON.stringify({ subject, message, page: window.location.pathname + window.location.search, screenshot: shot?.data ?? null }),
      });
      toast(out.message);
      setSubject(""); setMessage(""); setShot(null);
      onOpenChange(false);
    } catch (e) {
      setError(e instanceof ApiError ? e.message.replace(/ \(HTTP \d+\)$/, "") : "That did not send. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg" data-testid="feedback-dialog">
        <DialogHeader>
          <DialogTitle>Send feedback</DialogTitle>
          <DialogDescription>Goes to your firm’s support with the address of this page.</DialogDescription>
        </DialogHeader>
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); void send(); }}>
          <label className="block text-sm font-medium" htmlFor="feedback-subject">Subject</label>
          <Input id="feedback-subject" data-testid="feedback-subject" maxLength={200} value={subject} onChange={(e) => setSubject(e.target.value)} />
          <label className="block text-sm font-medium" htmlFor="feedback-message">What happened</label>
          <textarea id="feedback-message" data-testid="feedback-message" maxLength={5000} rows={6} value={message}
            onChange={(e) => setMessage(e.target.value)}
            className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" />
          <label className="block text-sm font-medium" htmlFor="feedback-shot">Screenshot (optional, PNG or JPEG up to 2 MB)</label>
          <input id="feedback-shot" type="file" accept="image/png,image/jpeg" className="block text-sm" onChange={(e) => pick(e.target.files?.[0])} />
          {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" disabled={busy || !subject.trim() || !message.trim()} data-testid="feedback-send">Send</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
