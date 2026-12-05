# Deploying Precentis to one server (plan 36)

The production stack is `deploy/docker-compose.prod.yml`: Caddy (automatic HTTPS) → api; ingest worker; background jobs;
Postgres 16 + pgvector; Redis; Gotenberg; ClamAV. Secrets live only in `deploy/.env.production` and `deploy/.env.compose`
on the server (0600) and in the owner's `seceret_pre` folder — never in git.

## First deploy (as done for the Mumbai instance, 30 Oct 2026)

1. **Server.** EC2 `t3.xlarge` (4 vCPU / 16 GB), Ubuntu 24.04, 80 GB encrypted gp3, Elastic IP; security group: 80/443
   open, 22 from the owner's IP only; Docker installed by user-data. Details in `seceret_pre/precentis-prod-instance.txt`.
2. **Code.** `rsync` `app/ scripts/ frontend/ requirements.lock Dockerfile docs/ARCHITECTURE.md` to `/opt/precentis/src`,
   `deploy/` to `/opt/precentis/deploy`.
3. **Image.** `docker build --build-arg VITE_SUPABASE_URL=… [--build-arg VITE_SUPABASE_PUBLISHABLE_KEY=…] -t precentis-api:latest .`
4. **Settings.** Copy `.env.production` and `.env.compose` (generated with random secrets) to `/opt/precentis/deploy`,
   `chmod 600`. `mkdir secrets && chmod 755 secrets` — the container user (uid 10001) must be able to list it even when empty.
5. **Database, first time only.** The request logins do not exist until the migrations and `provision_roles` have run,
   so the first migration runs with them blank:
   ```
   C="docker compose -f docker-compose.prod.yml --env-file .env.compose"
   $C up -d postgres redis gotenberg clamav
   $C run --rm --no-deps -e ENV=development -e APP_DATABASE_URL= -e AUTH_DATABASE_URL= api python scripts/migrate.py
   $C run --rm --no-deps -e ENV=development -e APP_DATABASE_URL= -e AUTH_DATABASE_URL= api python scripts/provision_roles.py
   ```
   `provision_roles` takes the passwords from `APP_DB_PASSWORD` / `AUTH_DB_PASSWORD` in `.env.production`.
6. **Demo data** (optional): a one-off container with development sign-in, reachable only inside itself, runs
   `scripts/seed_aster_rowe.py --force-db --limit-matters 40`; then every demo persona's password and authenticator are
   removed (`docs/runbooks/investor-access.md`), so only accounts made by `create_demo_access.py` can sign in.
   The migrations also create an empty "Default firm". On a server that serves one firm, suspend it
   (`scripts/create_firm.py --suspend FIRM-00001`). With two active firms and no sign-in domain on record, password
   sign-in cannot tell which firm a person belongs to, and refuses them.
7. **Start.** `$C up -d` — the api migrates (idempotent) and serves; worker and jobs follow once the api is healthy.
8. **Check.** `https://<domain>/api/system/ready` is 200; `production_problems()` is empty (the api refuses to start otherwise).

## Updating

From the owner's machine, with a clean working tree: `deploy/release.sh`. It syncs the code, builds the image (tagged
with the commit), rolls caddy/api/worker/jobs, waits for `/api/system/ready`, then runs `scripts/e2e_production_check.py`
(skip that with `SKIP_E2E=1`). Migrations run when the api starts. GitHub Actions cannot run until the account's billing
is fixed, so there is no CI deploy yet.

## The address

The app is at **https://app.precentis.com** (30 Oct 2026): a Cloudflare DNS record `app` → A 15.252.33.110 (the instance's Elastic IP since 2 Nov; it was 13.206.192.238), set to
DNS only (grey cloud), so that Caddy obtains and renews the Let's Encrypt certificate itself. The earlier
`13-206-192-238.sslip.io` is listed in `PRECENTIS_OLD_DOMAINS` and redirects (301) to the new address, path and all.
`precentis.com` and `www` remain the landing page.

## Changing the address

Set `PRECENTIS_DOMAIN` (and add the old one to `PRECENTIS_OLD_DOMAINS`) in `.env.compose`, and `PUBLIC_BASE_URL` /
`CORS_ORIGINS` in `.env.production`. Point the domain's A record at the Elastic IP, then run `$C up -d caddy api worker jobs`. Caddy fetches the certificate itself. Until then the instance answers at
`https://<elastic-ip-with-dashes>.sslip.io`.

## Switches held off on the Mumbai instance (30 Oct 2026)

`FEATURE_AGENT_OAUTH`, `FEATURE_AGENT_OAUTH_DESKTOP` and `FEATURE_RESEARCH` are `false` in `.env.production`.
- **OAuth** waits for the signed-in Allow/Withdraw browser pass (owner decision R5) and for Supabase to be set up as the
  firm's sign-in.
- **Research** waits for a CourtListener key.

MCP clients and agents connect in the meantime with a personal key (Settings → AI tools) or an agent key (Connect).

## Agent toolkits (Claude Code)

Two Claude Code plugins are installed for deploying and operating this stack. Restart Claude Code (or run
`/reload-plugins`) to load their MCP servers.
- **Cloudflare** (`cloudflare@cloudflare`): skills and the Cloudflare MCP server. It also comes with the `cf` CLI
  (`~/.local/bin/cf`, signed in with `cf auth login`). DNS for `precentis.com` lives there.
- **AWS Agent Toolkit** (`aws-core@claude-plugins-official`): the AWS MCP Server and AWS skills, for EC2, S3, IAM
  and CloudWatch work. Documentation and skills need no credentials. Actions on the account need a profile, made once
  by the owner: `aws configure --profile precentis` (region `ap-south-1`), using the keys in
  `seceret_pre/Precentis_admin_accessKeys.csv`. Start Claude Code with `AWS_PROFILE=precentis`.

## Sign-in through Supabase (6 Nov 2026)

Aster Rowe signs in through Supabase Auth (project `rlinmgdscdfcjvamhiyt`), and password + authenticator stays on as a
fallback.
- **Supabase side:** the OAuth 2.1 server is on, with Site URL `https://app.precentis.com` and authorization path
  `/ui/oauth/consent`. The client is `735e7034-b7f9-40c8-8598-151bb37651f8`: confidential, `client_secret_post`,
  redirect `https://app.precentis.com/api/auth/callback`. Its id and secret are in `seceret_pre/supabase-prod.env`.
- **Precentis side:** the firm's provider was saved with `PUT /api/admin/sign-in/provider` (Admin → Sign-in); the
  secret is encrypted at rest. The frontend is built with the publishable key, which `deploy/release.sh` reads from
  `supabase-prod.env`.
- **People:** a person signs in with a confirmed Supabase user whose email matches their Precentis member. Create one
  with `scripts/create_demo_access.py --supabase`, or with the admin API. `angel@asterrowe.example` is set up and was
  tested end to end in a browser.
- **SSH:** the path to `known_hosts_prod` contains a space, so pass it quoted inside the option:
  `-o 'UserKnownHostsFile="…/known_hosts_prod"'`.
