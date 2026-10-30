# Backups and restore (plan 36, single-server deployment)

## What runs

`deploy/backup.sh` runs from the `ubuntu` user's crontab at 02:30 UTC. It writes these to
`/opt/precentis/backups/<UTC stamp>/` (mode 0700):
- `db.dump`: `pg_dump -Fc` of `legal_memory`;
- `objects.tar.gz`: every stored original;
- `SHA256SUMS`.

It keeps the newest 7 copies on the server, then uploads each copy to `s3://precentis-prod-backups-510735888283/<stamp>/`.
That bucket is in Mumbai. It is private (all public access blocked), encrypted (SSE-S3) and versioned. Copies expire
after 35 days and old versions after 7. The log is `/opt/precentis/backups/backup.log`.

**The upload needs an instance role (owner action, once).** The `Precentis_admin` IAM user may not create roles. No keys
are stored on the server, so until a role is attached the backups stay on the server only, and each night's log says
`UPLOAD FAILED`. In the AWS console:
1. IAM → Roles → Create role → AWS service, EC2. Name it `precentis-prod-backup`. Add an inline policy that allows
   `s3:PutObject`, `s3:GetObject` and `s3:ListBucket` on `arn:aws:s3:::precentis-prod-backups-510735888283` and
   `arn:aws:s3:::precentis-prod-backups-510735888283/*`, and nothing else.
2. EC2 → instance `i-058d5c679161085f4` → Actions → Security → Modify IAM role → `precentis-prod-backup`.
3. On the server: `BACKUP_BUCKET=precentis-prod-backups-510735888283 /opt/precentis/deploy/backup.sh`. The log line
   should say `uploaded`.

## Restore drill (do it monthly, and after any change to the stack)

```
cd /opt/precentis/deploy; C="docker compose -f docker-compose.prod.yml --env-file .env.compose"
d=$(ls -1d /opt/precentis/backups/20*Z | tail -1); (cd "$d" && sha256sum -c SHA256SUMS)
$C exec -T postgres psql -U legal -d postgres -c "CREATE DATABASE restore_drill"
$C exec -T postgres pg_restore -U legal -d restore_drill --no-owner --exit-on-error < "$d/db.dump"
# compare counts of matters, documents, members and audit_events in legal_memory and restore_drill, then:
$C exec -T postgres psql -U legal -d postgres -c "DROP DATABASE restore_drill"
```

The first drill was on 30 Oct 2026. Both checksums were OK. The counts matched (41 matters, 876 documents, 82 people,
3,732 audit events), and the restore took 10 seconds. The objects archive held 3,245 entries.

## Restoring for real

1. `$C stop api worker jobs`.
2. Restore the database:
   `$C exec -T postgres psql -U legal -d postgres -c "DROP DATABASE legal_memory WITH (FORCE)" -c "CREATE DATABASE legal_memory"`,
   then `pg_restore … -d legal_memory < db.dump`. Role grants come back with `provision_roles.py` (deploy.md step 5).
3. Restore the files: `$C run --rm --no-deps api sh -c 'rm -rf /app/data/object_store/* && tar xzf - -C /app/data/object_store' < objects.tar.gz`.
4. `$C up -d`, then check `https://<domain>/api/system/ready` and run `scripts/e2e_production_check.py`.

To restore from S3, first copy the files down with `aws s3 cp --recursive s3://…/<stamp>/ ./<stamp>/`.
