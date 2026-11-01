import { useQueryClient } from "@tanstack/react-query";
import { endSignIn, useMySignIns } from "@/api/agents";
import { firmError } from "@/api/firm";
import { useSurface } from "@/api/surface";
import { SectionLabel } from "@/components/common/primitives";
import { useConfirm } from "@/components/common/Confirm";
import { Button } from "@/components/ui/button";
import { useApp } from "@/context/AppContext";
import { formatDateTime } from "@/lib/format";

/** Settings → connect an AI tool (Claude, an MCP client, an agent) with your own access, and the tools signed in as you now. */
export function ConnectAiTools() {
  const surface = useSurface();
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const signIns = useMySignIns(surface.agent_oauth_desktop);
  const mcpUrl = `${window.location.origin}/api/mcp`;
  if (!surface.mcp && !surface.agent_protocol) return null;
  const stop = async (familyId: string, label: string) => {
    if (!(await confirm({ title: `Sign ${label} out?`, description: "It stops at once and must sign in again to act for you.", confirmLabel: "Sign out", destructive: true }))) return;
    try {
      await endSignIn(familyId);
      toast(`${label} is signed out`);
    } catch (err) {
      toast(firmError(err));
    }
    await queryClient.invalidateQueries({ queryKey: [identityKey, "agents", "sign-ins"] });
  };
  return (
    <section className="max-w-2xl scroll-mt-8 space-y-3" id="ai-tools" data-testid="connect-ai-tools">
      <SectionLabel>Connect an AI tool</SectionLabel>
      <p className="text-sm text-muted-foreground">
        An AI tool connected here reads only what you may read and changes nothing by itself: what it proposes waits for a person under Approvals.
      </p>
      <ol className="list-decimal space-y-2 pl-5 text-sm">
        {surface.mcp && (
          <li>
            <span className="font-medium">Server address</span> for any MCP client (Claude, VS Code, an agent):{" "}
            <code className="rounded bg-secondary px-1.5 py-0.5 font-mono text-xs" data-testid="mcp-url">{mcpUrl}</code>
          </li>
        )}
        {surface.agent_oauth_desktop && (
          <li><span className="font-medium">Claude or a desktop app your firm registered:</span> add the server address as a connector; it sends you to sign in,
            then asks you to allow it. Allow the app once below under “AI agents acting for you”.</li>
        )}
        <li><span className="font-medium">Any other tool or agent:</span> make a key under Keys (“AI client only” or “AI agent (context API)”) and give it as
          <code className="mx-1 rounded bg-secondary px-1 font-mono text-xs">Authorization: Bearer prc_…</code>. Or connect a registered agent below.</li>
      </ol>
      {surface.agent_oauth_desktop && (signIns.data ?? []).length > 0 && (
        <div className="space-y-1">
          <div className="text-xs font-medium text-muted-foreground">Signed in as you now</div>
          <ul className="divide-y divide-border rounded-lg border border-border text-sm" data-testid="my-sign-ins">
            {(signIns.data ?? []).map((s) => (
              <li key={s.family_id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                <span>{s.label} <span className="text-muted-foreground">as {s.agent_name} · since {formatDateTime(s.created_at)}{s.last_used_at ? ` · last used ${formatDateTime(s.last_used_at)}` : ""} · ends {formatDateTime(s.expires_at)}</span></span>
                <Button size="sm" variant="outline" onClick={() => void stop(s.family_id, s.label)}>Sign out…</Button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
