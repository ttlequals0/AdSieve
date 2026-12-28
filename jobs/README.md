# Scheduled jobs

These jobs run outside the Worker. Workflows are restricted to `main` and
require the repository variable `ADSIEVE_JOBS_ENABLED=true` to run.
Python 3.14 is required.

| Job | Does |
|---|---|
| Backup, daily at 03:19 UTC | Exports D1 as compressed SQL to a private B2 bucket; deletes versions at least 30 days old |
| Mirror, daily at 06:23 UTC | Publishes `catalog.json` on `data` as a single root commit |
| Dedupe, daily at 04:43 UTC | Compares active patterns using MinusPod's comparison and thresholds |
| Refresh, Sundays at 05:13 UTC | Downloads Podcast Index and reports counts; applies changes only when configured |

Set these repository variables and secrets before enabling the workflows:

| Setting | Purpose |
|---|---|
| `ADSIEVE_URL` variable | HTTPS address of the deployed Worker |
| `ADSIEVE_ADMIN_TOKEN` secret | Worker admin token for mirror, dedupe, and refresh; see [Admin API](../docs/admin-api.md#authentication) |
| `CLOUDFLARE_ACCOUNT_ID`, `D1_DATABASE_ID` variables | Database to back up |
| `CLOUDFLARE_API_TOKEN` secret | A token limited to D1 for that account; see "Backup token" |
| `B2_BUCKET_ID` variable | Private bucket with an expiry rule covering `adsieve/` |
| `B2_APPLICATION_KEY_ID`, `B2_APPLICATION_KEY` secrets | Bucket-scoped key with `listBuckets`, `listFiles`, `writeFiles`, and `deleteFiles`. With `readBucketRetentions` the job also checks that no default object lock blocks expiry. A key made in the B2 web UI lacks it, and the job then logs a warning and skips that check |
| `SCOPE_MINIMUM` variable | Minimum active shows, chosen after reviewing the first report. Unset |
| `NETWORK_GROUPING` variable | Optional `publisher`, `owner_email_domain`, `feed_domain`, or `author`. Unset |
| `REFRESH_APPLY` variable | Set to `true` after reviewing counts and setting `SCOPE_MINIMUM`. Unset |

The mirror uses the workflow token with `contents: write`. Other jobs retain
read-only repository permissions. Branch rules must permit the workflow to
replace `data`. A lease prevents overwriting a concurrent export.

## Backup token

The backup workflow and the backup step of the deploy job use
`CLOUDFLARE_API_TOKEN`. Give it a token that can reach D1 and nothing else,
separate from the token used to deploy:

1. In the Cloudflare dashboard, open My Profile, then API Tokens, then Create
   Token, then Custom token.
2. Permissions: Account, D1, Edit. The export call is a POST. If Cloudflare's
   D1 export API page lists a lower permission as sufficient, use that permission. No
   Workers and no Zone permissions.
3. Account Resources: Include only the AdSieve account. Set an expiry and
   note the date.
4. Store it using `gh secret set CLOUDFLARE_API_TOKEN` and paste it at the
   prompt. Run the Database backup workflow by hand to confirm it.
5. Do not reuse the deploy token here. It is a separate secret,
   `CLOUDFLARE_DEPLOY_TOKEN`, that only the deploy job reads.

## Backup and restore

The backup uses [Cloudflare's D1 export API](https://developers.cloudflare.com/api/resources/d1/subresources/database/methods/export/) and streams the download to a
temporary gzip file. It checks the upload checksum and never publishes the
database as an Actions artifact. The bucket must be private with no default
object lock that prevents expiry.

Configure an upload-age lifecycle rule for `adsieve/`: hide after 29 days
and delete 1 day after hiding. A rule that deletes only old versions is
insufficient because each backup has a distinct filename. B2 applies lifecycle
rules periodically, so deletion lags the age boundary; the daily job also
deletes expired versions explicitly.

To restore, download a backup from the private bucket as `backup.sql.gz` and
load it into a new D1 database before changing the Worker's binding:

```bash
gunzip -c backup.sql.gz > backup.sql
uv run pywrangler d1 create adsieve-restore
uv run pywrangler d1 execute adsieve-restore --remote --file backup.sql
```

Check the restored data and migrations before pointing production to it.
Investigate any interrupted or failed scheduled backup: daily scheduling alone
does not guarantee a recovery point.

## Public mirror

`catalog.json` contains `format_version`, `generated_at`, and `patterns`. Pattern
fields match `PublicPattern`; show entries also include `show_hash`. Hidden,
removed, and archived patterns, writer IDs, IP hashes, and moderation details
are excluded. Failed pagination aborts publication.

After a takedown, run the mirror by hand so the text leaves the public
catalog before the next daily run: `gh workflow run mirror.yml --ref main`.

A new root commit replaces the `data` branch on each export. Old objects,
caches, forks, and downloaded copies can remain accessible, so replacing history
does not guarantee deletion; see
[GitHub's deletion limits](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository).

## Dedupe and refresh

Dedupe uses MinusPod's `SequenceMatcher` comparison, vendored from commit
`3cac6ed326b4e8f699b6a487fb0c0bec33e76cf1`, with the existing 0.95 duplicate
and 0.75 variant thresholds. Canonicalization uses the shared rules. It
groups by sponsor, language, and scope, retains older survivors, and respects
locked rows. A length bound skips comparisons that cannot reach the cutoff.
Duplicate linking and removal use a single admin transaction, which rechecks the
target's active status. Variants remain published.

The first refresh writes a report and makes no changes. Reports include
available source fields, ranked counts under each grouping, and unmatched
shows. Choose `SCOPE_MINIMUM` and `NETWORK_GROUPING` from that report, then set
`REFRESH_APPLY`. Source data comes only from
[Podcast Index](https://github.com/Podcastindex-org/database). An unavailable
download or incompatible schema fails the job before any writes.

Add reviewed platform objects (`id`, `name`, `signatures`) to
`jobs/platform-candidates.json`. Once apply mode is enabled, candidates above
the minimum publish automatically. Unknown feed domains remain report data.
Networks become candidates and trigger a webhook; approval remains in the
admin API. Missing publisher data is reported rather than inferred.

An active show has an episode within the previous 12 calendar months.
Matched inactive shows are archived; returning shows resume only eligible
patterns. A show absent from the dump is left unchanged.

Run without writes to inspect the current catalog and a downloaded dump:

```bash
PYTHONPATH=backend uv run --group jobs python -m jobs.dedupe --report dedupe.json
PYTHONPATH=backend uv run --group jobs python -m jobs.refresh_scopes --database podcastindex.db --report scopes.json
```

Both commands read `ADSIEVE_URL` and `ADSIEVE_ADMIN_TOKEN` from the environment.

A manual run of the Dedupe or Podcast Index refresh workflow is report-only
unless its `apply` input is set; the input defaults to false. A scheduled run
always has `apply` enabled, but refresh applies nothing unless `REFRESH_APPLY` is
`true`. To inspect the current catalog, dispatch each with `apply` disabled, then
download the report artifact:

```bash
gh workflow run dedupe.yml --ref main -f apply=false
gh workflow run refresh-scopes.yml --ref main -f apply=false
gh run download <run-id>
```


## Seed checks and the MinusPod pins

`.github/workflows/main.yml` checks out MinusPod twice in the `checks` job:

- An older pin, exposed as `MINUSPOD_DIR`, retains `patterns/community/`, which MinusPod removed at cutover. The seed tests read it. Keep the pin on a commit that still contains that directory, and move it only after the seed checks read the `data` branch mirror instead.
- A current pin, exposed as `MINUSPOD_CURRENT_DIR`, supplies the shared rules module, its test vectors, and the seed data that `tests/test_minuspod_parity.py` compares. The test fails in CI when the checkout is missing and skips locally.

`scripts/import_seed_patterns.py` reads `patterns/community/` as well, so rerunning
it requires a MinusPod checkout at the older pinned commit.

## Worker cron tasks

The Worker runs the bounded housekeeping deletes on cron triggers in
`backend/app/services/maintenance.py`:

| Cron (UTC) | Does, per run |
|---|---|
| `7 * * * *` | Deletes up to 100 hidden patterns older than `hidden_retention_days` (90) with their votes, change rows, and links, and up to 500 hidden votes past the same age. Deleting a logged removal raises `changes_floor` to its sequence number |
| `37 * * * *` | Deletes up to 1000 `rate_counters` rows from days before today |
| `47 */6 * * *` | Caps up to 5 patterns whose stored variants are over 5 on a side, in a single database batch. It repairs every pattern that still holds text, including strike-removed, admin-removed, and shadowbanned ones, saves each original list in `pattern_variant_overflow` first, and never touches a taken-down pattern. Patterns in the changes feed are logged as a change; show-tier patterns reach clients at their next show lookup. The task does nothing once no row is over the limit. Before repairing, the run deletes saved lists older than `hidden_retention_days` (90 by default) |

A backlog drains over subsequent runs. The expressions in `wrangler.toml` must match
the expressions in the module; a test checks it.
