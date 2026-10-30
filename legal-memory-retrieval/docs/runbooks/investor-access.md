# Investor and trial access (plan 36)

Investors use one shared demo firm (Aster Rowe, slug `aster-rowe`). Each person has their own account with a password, an
authenticator app (set up at first sign-in), daily limits, and an end date. Each person can also connect their own AI tool.
Credentials go only into an owner-only file: on the server first, then `seceret_pre/precentis-prod-credentials.md`.
They never go in git or chat.

```
C="docker compose -f docker-compose.prod.yml --env-file .env.compose"     # on the server, in /opt/precentis/deploy
```

## Give someone access

```
$C exec api python scripts/create_demo_access.py --firm aster-rowe \
    --investor "Ada Lovelace <ada@example.com>" --days 30 --mcp-keys --out /app/var/access-new.md
$C cp api:/app/var/access-new.md ./access-new.md && $C exec api rm /app/var/access-new.md
```

Then copy the file to the owner's machine with `scp`, append it to `precentis-prod-credentials.md` (mode 0600), and delete
it from the server. Send each person their own block through a private channel.

Defaults per investor:
- 60 AI requests, 25 file uploads, 600 requests from AI tools and 400,000 model tokens per day (UTC);
- the `partner` role, so they can read the demo matters;
- access for 30 days.

Change these with `--ai-requests`, `--uploads`, `--agent-calls`, `--ai-tokens`, `--days` or `--investor-role`. Running the
script again keeps an existing person's password unless `--reset` is given.

## Change limits, extend, or end access

- **Admin → People → Limits…** sets one person's daily limits and end date. Leaving a field blank means "use the firm
  default". The firm defaults are in Settings → Usage limits.
- To end access now, set the end date to today or deactivate the person in Admin → People. Their sessions and keys stop
  working on their next request.
- Each person sees their own use in Settings → My usage. Over a limit, they get a 429 with a message that names the limit
  and says it resets at midnight UTC.

## After seeding demo data

The seed runs with development sign-in and should leave no passwords or keys. Make sure of that **before** running
`create_demo_access.py`, so that only the accounts it makes can sign in:

```
$C exec -T postgres psql -U legal -d legal_memory -v firm="'FIRM-00002'" <<'SQL'
DELETE FROM member_totp        WHERE member_id IN (SELECT member_id FROM members WHERE firm_id = :firm);
DELETE FROM member_credentials WHERE member_id IN (SELECT member_id FROM members WHERE firm_id = :firm);
UPDATE api_keys SET revoked_at = now() WHERE revoked_at IS NULL AND firm_id = :firm;
SQL
```

## End-to-end check

`scripts/e2e_production_check.py https://<domain> <credentials.md> --check-account <email> --admin <email>` signs in as a
dedicated check account (never an investor's account) and covers Ask, upload, MCP, an agent proposal approved by a person,
and a cap that refuses with 429. It prints PASS or FAIL for each step and nothing secret.

## The demo firm's content (plan 36)

The 40 Aster Rowe matters hold full-length documents drafted from one case file per matter, so documents in a matter
agree with one another.
- **Agreements and reports run 20 to 30 pages; pleadings, statements, advice, minutes, notes and letters are at real
  length.** The other side's documents arrive as PDFs and spreadsheets are .xlsx. There are no .txt or .csv files.
- **Nothing appears twice.** A draft that became the signed or filed version is one document with its versions.
- **Every person in the files is fictional.** A check replaces any real judge, official or public figure the model
  names.

1. **Draft or refresh the text** (on a machine with the Azure settings; cached, so a rerun drafts only what is missing):
   `python scripts/case_corpus.py --env <file with AZURE_*> --limit-matters 40`. That is 518 documents, about 1.8M
   words; Azure's per-minute token limit makes a fresh run take about an hour.
2. **Copy the text** (`var/case_corpus/`) to `/opt/precentis/src/var/case_corpus/` on the server.
3. **Rebuild the server** with `deploy/reseed_demo.sh`, on the server. The site is down while it runs, about an hour.
   - It takes a backup and keeps the three access accounts' passwords and authenticators.
   - It empties the database and file store, migrates, seeds the matters and their documents, and removes seeded
     logins.
   - It recreates the accounts and adds the diary, arguments, firm templates, projects and the investor's news
     (`scripts/seed_demo_extras.py`).
   - The investor gets a new AI-tool key, which is in `access-investor.md` in that run's backup folder. Copy it into
     the credentials file, then delete the file.
4. **Fill the investor's Approvals queue** with real agent work, over HTTPS:
   `python scripts/demo_agent_proposals.py https://<domain> <credentials.md> --admin <email>`
