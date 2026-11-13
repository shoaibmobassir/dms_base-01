# Runbook — a client's own stack on the production server (plan 39)

> **Simpler path, used for Vinvere Legal:** a firm inside the main app. Create the firm (`create_firm.py`), then
> `firm_embedding_profile.py set --firm X --profile bge-m3-1024` and `firm_embedding_profile.py parser --firm X
> --parser nvidia`. Keys are server secrets `embedding_api_key` and `nvidia_api_key` (comma-separated keys allowed),
> owned by uid 10001, mode 0400. With several active firms set `SIGN_IN_FALLBACK_FIRM` to the original firm; the new
> firm signs in at `/?firm=<slug>` or by its email domain. Import an archive with `scripts/import_folder.py`. The
> separate stack below is for a client whose data must live in its own database.

A client stack is a second Compose project on the production EC2 server. It has:

- its own api, worker, jobs and cache;
- its database in the client's Supabase project;
- its own embedding profile and PDF parser.

It shares the main stack's Gotenberg, ClamAV and Caddy. Replace `<slug>` (e.g. `northgate`), `<domain>` and
`<ref>` (the Supabase project ref) below.

## 1. Supabase project (owner, once)

1. Create the project in **ap-south-1 (Mumbai)**, beside the server. Keep the database password.
2. Database → Extensions: enable **vector** and **pg_trgm** in schema `public`.
   - Our SQL writes `::vector` without a schema.
   - If they are already enabled in `extensions`, check that `SHOW search_path` for a new role includes
     `extensions`.
3. Connect → **Session pooler** string: `aws-0-ap-south-1.pooler.supabase.com:5432`, user `postgres.<ref>`.

## 2. Server folders and secrets (once)

```bash
ssh … ubuntu@15.252.33.110
sudo mkdir -p /opt/precentis-<slug>/{src,deploy/secrets} && sudo chown -R ubuntu: /opt/precentis-<slug>
cd /opt/precentis-<slug>/deploy
cp /dev/null .env.production && chmod 600 .env.production   # fill from deploy/client/env.client.example
printf %s '<openrouter key>' > secrets/embedding_api_key
printf %s '<nvapi- key>'     > secrets/nvidia_api_key
chmod 600 secrets/*
```

Use new random values for the three 64-character secrets. Never reuse the main stack's values.

## 3. First release, roles and firm

```bash
CLIENT_SLUG=<slug> CLIENT_DOMAIN=<domain> deploy/client/release_client.sh   # builds, migrates on start
cd /opt/precentis-<slug>/deploy
dc="docker compose -f docker-compose.client.yml --env-file .env.compose"
$dc run --rm client-api python scripts/provision_roles.py   # APP_DB_PASSWORD / AUTH_DB_PASSWORD in the env
$dc run --rm client-api python scripts/create_firm.py --list
$dc run --rm client-api python scripts/firm_embedding_profile.py set --firm FIRM-00001 --profile bge-m3-1024
$dc run --rm client-api python scripts/firm_embedding_profile.py show
```

Then rename the firm and create its first administrator with `scripts/create_firm.py`.

## 4. Domain

1. DNS: an `A` record from `<domain>` to `15.252.33.110`, DNS only. This needs the owner's go-ahead.
2. Copy `deploy/client/site.caddy` to `/opt/precentis/deploy/sites/<slug>.caddy` and fill in the domain and slug.
3. Validate the config: `docker exec precentis-caddy-1 caddy validate --config /etc/caddy/Caddyfile`.
4. If it is valid, reload: `docker exec precentis-caddy-1 caddy reload --config /etc/caddy/Caddyfile`.

The main stack's Caddy needs the `./sites` mount (`deploy/docker-compose.prod.yml`). Adding it recreates the Caddy
container once, which takes a few seconds.

## 5. Check

- `https://<domain>/api/system/ready` returns 200.
- Upload a scanned PDF:
  - the worker log shows "parsing model read N of N pages";
  - `firm_embedding_profile.py show` shows all chunks with `bge-m3-1024` vectors;
  - an Ask question cites the document.

## Rollback

```bash
docker compose -f docker-compose.client.yml --env-file .env.compose down   # data stays in Supabase
rm /opt/precentis/deploy/sites/<slug>.caddy && docker exec precentis-caddy-1 caddy reload --config /etc/caddy/Caddyfile
```

The main stack is unaffected throughout.
