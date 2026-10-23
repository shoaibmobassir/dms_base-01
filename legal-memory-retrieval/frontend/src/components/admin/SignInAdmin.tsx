import { formatDateTime } from "@/lib/format";
import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  SCOPE_WORDS,
  clearAuthenticator,
  createServiceAccount,
  endAllSessions,
  removeFirmProvider,
  revokeKey,
  rotateKey,
  saveFirmProvider,
  sendPasswordLink,
  useAllKeys,
  useFirmProvider,
  type NewKey,
} from "@/api/auth";
import { OneTimeSecret } from "@/components/common/OneTimeSecret";
import { DataTable } from "@/components/common/DataTable";
import { EmptyState, SectionLabel, TableSkeleton } from "@/components/common/primitives";
import { useConfirm } from "@/components/common/Confirm";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApp } from "@/context/AppContext";
import { SettingsSection } from "@/components/admin/FirmConfig";
import { useAdminUsers } from "@/api/access";

const when = (iso: string | null) => (iso ? formatDateTime(iso) : "never");

/** How the firm's people sign in: its own single sign-on provider, the policy settings, and per-person help. */
export function SignInSection() {
  return (
    <div className="space-y-10" data-testid="admin-sign-in">
      <Provider />
      <section className="space-y-3">
        <SectionLabel>Policy</SectionLabel>
        <SettingsSection only="Sign-in" />
      </section>
      <People />
    </div>
  );
}

function Provider() {
  const q = useFirmProvider();
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const [issuer, setIssuer] = useState("");
  const [clientId, setClientId] = useState("");
  const [secret, setSecret] = useState("");
  const [scopes, setScopes] = useState("openid email profile");
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);

  if (q.isPending) return <TableSkeleton rows={3} />;
  if (q.isError) return <EmptyState icon="lock" title="You cannot manage sign-in" />;
  if (!loaded) {
    // Fill the form from what is saved, once. The secret is never sent back.
    const p = q.data.provider;
    if (p) {
      setIssuer(p.issuer);
      setClientId(p.client_id);
      setScopes(p.scopes);
    }
    setLoaded(true);
  }
  const saved = q.data.provider;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await saveFirmProvider({ issuer: issuer.trim(), client_id: clientId.trim(), client_secret: secret || undefined, scopes });
      setSecret("");
      toast("Single sign-on saved");
      await queryClient.invalidateQueries({ queryKey: [identityKey, "sign-in-provider"] });
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not save");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="max-w-2xl space-y-3">
      <SectionLabel>Single sign-on</SectionLabel>
      <p className="text-sm text-muted-foreground">
        Connect your identity provider (Microsoft Entra ID, Okta, Google Workspace). Register Precentis with it as a web application, with this
        redirect address:
      </p>
      <code className="block break-all rounded-md border border-border bg-secondary/40 px-3 py-2 font-mono text-sm" data-testid="redirect-uri">
        {q.data.redirect_uri}
      </code>
      <form onSubmit={submit} className="space-y-2" data-testid="provider-form">
        <Input placeholder="Provider address, e.g. https://login.microsoftonline.com/…/v2.0" aria-label="Provider address" value={issuer}
          onChange={(e) => setIssuer(e.target.value)} />
        <Input placeholder="Client id" aria-label="Client id" value={clientId} onChange={(e) => setClientId(e.target.value)} />
        <Input type="password" autoComplete="off" aria-label="Client secret" value={secret} onChange={(e) => setSecret(e.target.value)}
          placeholder={saved ? "Client secret (leave empty to keep the saved one)" : "Client secret"} />
        <Input placeholder="Scopes" aria-label="Scopes" value={scopes} onChange={(e) => setScopes(e.target.value)} />
        <div className="flex gap-2">
          <Button type="submit" size="sm" disabled={busy || !issuer.trim() || !clientId.trim() || (!saved && !secret)}>
            {busy ? "Checking the provider…" : saved ? "Save" : "Connect"}
          </Button>
          {saved && (
            <Button type="button" size="sm" variant="outline"
              onClick={async () => {
                if (!(await confirm({ title: "Remove single sign-on?", description: "People who sign in only this way will not be able to sign in until another method is set up.",
                  confirmLabel: "Remove", destructive: true }))) return;
                await removeFirmProvider();
                setIssuer(""); setClientId(""); setLoaded(false);
                await queryClient.invalidateQueries({ queryKey: [identityKey, "sign-in-provider"] });
              }}>
              Remove
            </Button>
          )}
        </div>
        {saved && <p className="text-xs text-muted-foreground">Saved {when(saved.updated_at)}{saved.updated_by ? ` by ${saved.updated_by}` : ""}.</p>}
      </form>
    </section>
  );
}

function People() {
  const users = useAdminUsers();
  const { toast } = useApp();
  const confirm = useConfirm();
  const [link, setLink] = useState<{ name: string; url: string } | null>(null);
  const [q, setQ] = useState("");
  if (users.isPending) return <TableSkeleton />;
  if (users.isError) return null;
  const list = users.data.filter((u) => u.active !== false && (!q || `${u.name} ${u.role}`.toLowerCase().includes(q.toLowerCase())));
  const act = async (fn: () => Promise<unknown>, done: string) => {
    try { await fn(); toast(done); } catch (err) { toast(err instanceof Error ? err.message : "Not done"); }
  };
  return (
    <section className="space-y-3">
      <SectionLabel right={<Input className="w-56" placeholder="Filter people" aria-label="Filter people" value={q} onChange={(e) => setQ(e.target.value)} />}>
        Help someone sign in
      </SectionLabel>
      {link && (
        <OneTimeSecret title={`Link for ${link.name}`} value={link.url} onDone={() => setLink(null)}
          note="This server cannot send email, so pass the link to them yourself. It works once, for 7 days." />
      )}
      <DataTable
        testId="sign-in-people"
        rows={list}
        getRowKey={(u) => u.member_id}
        empty={<EmptyState title="No people match" />}
        columns={[
          { key: "person", header: "Person", render: (u) => <div>{u.name}<div className="text-xs text-muted-foreground">{u.role}</div></div> },
          {
            key: "actions",
            header: "",
            render: (u) => (
              <div className="flex flex-wrap justify-end gap-1">
                <Button size="sm" variant="outline" onClick={() => void act(async () => {
                  const r = await sendPasswordLink(u.member_id);
                  // The link is only shown here when the server could not email it.
                  if (r.link) setLink({ name: u.name, url: r.link });
                }, "Password link sent")}>Send password link</Button>
                <Button size="sm" variant="outline" onClick={async () => {
                  if (await confirm({ title: `Clear ${u.name}'s authenticator?`, description: "They set up a new one at their next sign-in.", confirmLabel: "Clear" }))
                    void act(() => clearAuthenticator(u.member_id), "Authenticator cleared");
                }}>Reset authenticator</Button>
                <Button size="sm" variant="outline" onClick={async () => {
                  if (await confirm({ title: `Sign ${u.name} out everywhere?`, confirmLabel: "Sign out", destructive: true }))
                    void act(() => endAllSessions(u.member_id), "Signed out");
                }}>Sign out everywhere</Button>
              </div>
            ),
          },
        ]}
      />
    </section>
  );
}

/** Every key in the firm, and service accounts for other systems. */
export function KeysSection() {
  const [revoked, setRevoked] = useState(false);
  const keys = useAllKeys(revoked);
  const { identityKey, toast } = useApp();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const [made, setMade] = useState<NewKey | null>(null);
  const [purpose, setPurpose] = useState<"sync" | "scim">("scim");
  const [name, setName] = useState("");
  const refresh = () => queryClient.invalidateQueries({ queryKey: [identityKey, "keys-all"] });

  const create = async (e: FormEvent) => {
    e.preventDefault();
    try {
      setMade(await createServiceAccount({ purpose, name: name.trim() || undefined }));
      setName("");
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not make the account");
    }
  };

  return (
    <div className="space-y-8" data-testid="admin-keys">
      <section className="max-w-2xl space-y-3">
        <SectionLabel>A service account for another system</SectionLabel>
        <p className="text-sm text-muted-foreground">
          Directory provisioning (Entra, Okta) uses one with a key that reaches only <code>/scim/v2</code>. The practice-system sync uses one that
          reaches only the sync routes. Neither can open a document.
        </p>
        {made && <OneTimeSecret title={`Key for “${made.label}”`} value={made.secret} onDone={() => setMade(null)} />}
        <form onSubmit={create} className="flex flex-wrap items-end gap-2">
          <select aria-label="Purpose" value={purpose} onChange={(e) => setPurpose(e.target.value as "sync" | "scim")}
            className="h-9 rounded-md border border-input bg-card px-2 text-sm">
            <option value="scim">Directory provisioning</option>
            <option value="sync">Practice-system sync</option>
          </select>
          <Input className="w-56" placeholder="Name (optional)" aria-label="Account name" value={name} onChange={(e) => setName(e.target.value)} />
          <Button type="submit" size="sm">Make account and key</Button>
        </form>
      </section>

      <section className="space-y-3">
        <SectionLabel right={
          <label className="flex items-center gap-2 text-xs text-muted-foreground">
            <input type="checkbox" checked={revoked} onChange={(e) => setRevoked(e.target.checked)} /> Show stopped keys
          </label>}>
          Every key in the firm
        </SectionLabel>
        {keys.isPending ? <TableSkeleton /> : keys.isError ? <EmptyState icon="lock" title="You cannot manage keys" /> : (
          <DataTable
            testId="all-keys"
            rows={keys.data}
            getRowKey={(k) => k.key_id}
            empty={<EmptyState title="No keys" />}
            columns={[
              { key: "label", header: "Key", render: (k) => <div>{k.label}<div className="font-mono-id text-xs text-muted-foreground">{k.key_id} · {k.prefix}…</div></div> },
              { key: "holder", header: "Acts as", render: (k) => <div>{k.holder_name}{k.is_service && <span className="ml-2 rounded bg-secondary px-1.5 text-xs">service</span>}</div> },
              { key: "scopes", secondary: true, header: "May", render: (k) => <span className="text-xs">{k.scopes.map((s) => SCOPE_WORDS[s]).join(", ")}</span> },
              { key: "used", secondary: true, header: "Last used", render: (k) => <span className="text-xs text-muted-foreground">{when(k.last_used_at)}</span> },
              { key: "ends", secondary: true, header: "Ends", render: (k) => <span className="text-xs text-muted-foreground">{k.revoked_at ? `stopped ${when(k.revoked_at)}` : k.expired ? "expired" : k.expires_at ? when(k.expires_at) : "never"}</span> },
              {
                key: "act", header: "", render: (k) => k.revoked_at ? null : (
                  <div className="flex justify-end gap-1">
                    <Button size="sm" variant="outline" onClick={async () => {
                      if (await confirm({ title: `Replace “${k.label}”?`, description: "The old secret stops working at once.", confirmLabel: "Replace" }))
                        try { setMade(await rotateKey(k.key_id)); await refresh(); } catch (err) { toast(err instanceof Error ? err.message : "Not done"); }
                    }}>Replace</Button>
                    <Button size="sm" variant="outline" onClick={async () => {
                      if (await confirm({ title: `Stop “${k.label}”?`, description: "Anything using it is refused from now on.", confirmLabel: "Stop key", destructive: true }))
                        try { await revokeKey(k.key_id); await refresh(); } catch (err) { toast(err instanceof Error ? err.message : "Not done"); }
                    }}>Stop</Button>
                  </div>
                ),
              },
            ]}
          />
        )}
      </section>
    </div>
  );
}
