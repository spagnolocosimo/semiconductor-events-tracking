# Semiconductor Earnings & Strategic Intelligence

Version 0.1 — local, dependency-free research pipeline for The Semiconductor Research & Intelligence. Python 3.11+; SQLite is the durable source of truth. No API key, paid service or model is required for this baseline.

## Quick start (Windows PowerShell, macOS or Linux)

Extract the ZIP, open a terminal in this directory, and run:

```sh
python -m unittest discover -s tests -v
python -m sri --db demo.sqlite events examples/events.csv
python -m sri --db demo.sqlite ingest examples/documents.json
python -m sri --db demo.sqlite export --out demo-exports --include-demo
```

All example statements and company names are synthetic. Do not mix the demo with production research. The example watchlist is a proposed universe, not a verified security-master mapping or a live feed.

## Real research workflow

1. Copy `examples/events.csv` to a private working directory and replace the rows with verified events. Set `is_demo=0`. Choose a stable event ID (e.g. issuer + fiscal period + event type), even if the date changes. Fiscal period is issuer-defined, not assumed equal to calendar quarter.
2. Obtain authorized English transcripts, save them as UTF-8 text files, and create a manifest using `examples/documents.json` as a template. Set rights to `owned`, `licensed` or `permitted` only when you have checked the actual terms. Use the original publication date and source URL; do not substitute the event or retrieval date.
3. For speaker attribution, put `[CEO | Name | prepared]`, `[CFO | Name | prepared]`, or `[analyst | Name | qa]` on separate lines before their statements. Untagged speech is marked unknown. Manual speaker annotation is required in this version.
4. Run:

```sh
python -m sri init
python -m sri events private/events.csv
python -m sri ingest private/documents.json
python -m sri export
```

Repeat with new data. The SQLite database retains documents and analysis; identical transcript content for the same event/source is ignored, while changed text creates a revision. The event manifest updates existing stable IDs. Each ingest batch is transactional. Export regenerates snapshots, not append-only CSVs. Back up `data/intelligence.sqlite` when the writer is idle. Never delete the database to refresh reports.

## Output contract

| File/table | Contents |
|---|---|
| `data/intelligence.sqlite` | Events, full authorized text, revisions, analysis versions, evidence sentences |
| `exports/events.csv` | Event dates, fiscal periods, status, company, source |
| `exports/documents.csv` | Document provenance, publication and acquisition dates, rights, hashes, revisions |
| `exports/keywords.csv` | 15 topic families, counts including zeros, normalized rate and denominator |
| `exports/terms.csv` | Top 100 non-stopword tokens per selected event |
| `exports/signals.csv` | Candidate strategic signals, speaker, role, section, source and line number |
| `exports/monthly_momentum.csv` | Pooled mentions per 10,000 words and company breadth by calendar month |
| `exports/intelligence.json` | All exported tables with analysis version metadata |

Raw transcripts and evidence sentences are intentionally not included in exported CSV/JSON; inspect them locally using SQLite. The exports can still be subject to contract restrictions; review provider terms before commercial distribution. CSV cells with spreadsheet formula prefixes are escaped. JSON preserves original metadata values.

## Analytics and interpretation

- Topic rate = matched mentions / transcript word count × 10,000. Speaker headers are excluded. Topic families can overlap, and not every term has an alias.
- Signal matching uses transparent English regex patterns. Candidates are not verified claims. Questions, negation, and conditional/forward language are flagged; manual review is necessary. A sentence may match multiple signals. No sentiment model or forecast score is claimed.
- One selected transcript per event prevents alternate sources from inflating aggregate counts. Selection: latest revision of each source, then latest publication date, then URL order. This heuristic may favor a less complete transcript; future versions should add explicit source precedence and completeness.
- Monthly pooled frequency weights long transcripts more heavily. Company coverage is reported; changing coverage can distort trends. Do not interpret calendar-month change as a causal or predictive signal without matched-cohort controls.
- Dates are distinct: event date, original transcript publication date and UTC acquisition timestamp. No point-in-time event metadata history is implemented yet; do not use this MVP for historical trading backtests.
- For a changed analysis algorithm, bump `VERSION` in `sri/core.py`, run `python -m sri reanalyze`, and export. Previous analyses remain in SQLite.

## GitHub

Create a repository named `semiconductor-strategic-intelligence`, preferably private, and upload this directory's contents including `.github`. The supplied workflow runs tests and the synthetic demo on push, PR or manual dispatch. It does NOT run real collection, use secret credentials, or persist the production database on ephemeral Actions runners. Keep real inputs and SQLite backups in private persistent storage. Do not commit credentials, licensed transcripts or production databases. If automated collection is later enabled, use a single writer and persistent database or durable object storage, not Actions cache as the source of truth.

## Next implementation stages

1. Source registry: validate issuer IR pages and calendars for the priority watchlist; implement permitted feed/API adapters with retries and explicit source provenance.
2. Transcript acquisition: prefer official or licensed transcripts; add permitted audio download and transcription, speaker segmentation and quality checks. No scraping paywalls or circumventing access restrictions.
3. Structured AI extraction: schema-constrained output, quantified guidance, units, time horizons, verbatim evidence checked against source, reviewer decisions, prompt/model versioning.
4. Historical comparisons: matched companies and fiscal quarters, CEO/CFO vs analyst breakdown, event type stratification, independent company breadth and conflicting signals.
5. Forecast validation: point-in-time financial targets, chronological walk-forward tests, financial-only benchmark, error metrics and uncertainty. Only then publish validated indices.
6. Production: automated scheduled ingestion, database backup, monitoring and terminal API. Keep published outputs separate from restricted raw source material.

## Current limitations

No live event discovery, provider integration, audio transcription, LLM extraction, forecasting, or scheduled collection is implemented. No real earnings data were collected. English only. The included GitHub workflow has been authored but not executed on GitHub. Local tests and synthetic execution are the validated scope.

## v0.2 — Event discovery

The existing database migrates additively. No transcript records are deleted. Source registry, event provenance, observation history and collection runs are stored separately. SEC records represent disclosure filing dates, RSS records represent event notice publication dates, and only calendar CSV records represent explicitly supplied conference dates. Do not equate these dates. SEC adapter covers recent 8-K Item 2.02 filings for eight US issuers; historical archive files and foreign issuer 6-K parsing are not implemented. NVIDIA official event RSS is configured; the endpoint was identified from its IR RSS page but live XML was not retrieved in the build environment. RSS notices do not automatically resolve conference dates. Other company event feeds and calendar API integrations are future work.

```bash
python -m sri sources config/sources.csv
# Set SEC_USER_AGENT to your organization and real email in your shell first.
python -m sri discover --since 2026-09-01
python -m sri export
```

Run only a provider with `--provider sec`, `--provider rss`, or `--provider calendar_csv`. Calendar paths are relative to `--root` (default current directory). Enable your own verified CSV source in config; the synthetic example is disabled by default. Fiscal periods must use consistent issuer-specific labels (e.g. FY2026Q4). For earnings calls with known fiscal periods, cross-source observations merge; otherwise source ID + external ID identify events. First observed source is canonical, other observations are retained for review; conflicts are not resolved automatically. Old calendar events are not marked completed simply because their date passed. Repeated identical observations do not create new history. No automatic reconciliation with manually imported v0.1 events is attempted. Collection errors are persisted and return nonzero exit status. Source/run logs remain in SQLite; event provenance and observation history export to `event_sources.csv`, `event_observations.csv`, and `discovery.json` (demo excluded by default). 

### Daily GitHub collection

Use a **private** repo. Set Actions variable `ENABLE_DISCOVERY=true` only after reviewing source terms and setting secret `SEC_USER_AGENT` to a real contact string. The workflow runs daily at 05:15 UTC (06:15 CET / 07:15 CEST), or manually. It persists a **separate discovery-only** SQLite file on branch `discovery-state`, not your local transcript database. Do not add licensed transcripts or secrets to that branch. Branch protection must allow the workflow to push; Git history will grow over time, so migrate to durable external database storage at scale. Exports are workflow artifacts; they are not automatically published. Source failures make the job fail after successful records and logs are persisted, if the state push itself succeeds. GitHub execution and live network behavior are not verified locally. SEC documentation: https://www.sec.gov/search-filings/edgar-application-programming-interfaces ; NVIDIA feed registry: https://investor.nvidia.com/investor-resources/rss/default.aspx .

### Validation

`python -m unittest discover -s tests -v` runs core and discovery tests using synthetic data and mocked network responses. No production events are included in demo data. SEC and RSS live access must be verified on your machine or GitHub before relying on coverage. The GitHub workflow is opt-in.

## v0.3 — approved transcript acquisition

Backward-compatible SQLite extension. The discovery database and private transcript database must remain separate. Existing local databases can be opened in place (back up first); new tables are created automatically. The GitHub discovery workflow now checks that no documents or acquisition jobs are present before persisting its state.

```bash
python -m sri --db private/demo.sqlite events examples/events.csv
python -m sri --db private/demo.sqlite queue examples/acquisition_jobs.json
python -m sri --db private/demo.sqlite acquire
python -m sri --db private/demo.sqlite acquire --refresh
python -m sri --db private/demo.sqlite export --out private/demo-exports --include-demo
```

The queue manifest ties an explicitly approved transcript to an existing completed event. Required fields: job_id, event_id, method, locator, source_url, published_date, rights, rights_basis. Optional: language (English only), completeness (full/partial/unknown, supplied by reviewer). Use a new job ID for changed specifications. A refresh checks content hashes; changed inputs create a new document revision. Jobs and processing attempts persist in SQLite. Failed jobs retry on the next run. Do not put credentials, signed URLs or confidential rights notes in manifests or exports. Run only trusted, operator-reviewed manifests; HTTPS input is not a sandbox for untrusted URLs. Public availability is not a license. The legacy ingest command remains available, but the queue provides stronger provenance and permissions checks.

Methods:
- `local_text`: UTF-8 transcript under `--root` (default current directory), up to 5 MB.
- `https_text`: approved HTTPS plain-text URL, requires `acquire --allow-network`; no HTML extraction or automatic scraping. Network connector tested with injected response only.
- `local_audio`: authorized audio under root, up to 25 MB; requires `external_processing_allowed: true`, `acquire --allow-audio`, API key and optional SDK (`pip install -r requirements-audio.txt`). `SRI_TRANSCRIPTION_MODEL` defaults to `gpt-transcribe`; configure a supported model if needed. No live audio request was made in validation. Long recordings must be split and reconciled externally. Anonymous speech stays unknown; no automatic role inference. Do not interpret unknown-role signals as confirmed management statements.

The normalized speaker format is `[CEO | Name | prepared]`, `[analyst | Name | qa]`, etc. Only use source-verified speaker and section labels. Quality export includes word counts, labeled-word counts, Q&A word counts, declared completeness and review flags. It is not a measured transcription accuracy score. Cross-source selection prefers declared full transcripts to unknown and partial ones, then applies the existing publication-date tie-break. Latest revision within each source is still used.

New exports: `transcript_quality.csv`, `transcript_quality.json`. Raw transcript text remains in the private SQLite database. Derived exports still require contractual review before commercial publication. Protect private database and exports with appropriate access controls and backups. No automatic transcript/webcast discovery, paid-provider connectors, live API testing, speaker diarization or audio chunk assembly is implemented in this release. These remain follow-up tasks. See `examples/acquisition_jobs.json` and `tests/test_acquisition.py`.


## v0.3.2 — Historical discovery

The scheduled workflow requests SEC recent submissions from 2023-01-01 onward. This is a lower date bound, not a guarantee of full historical coverage: archived submissions and non-US issuer call calendars require separate adapters. The state branch now retains the latest public event CSV/JSON and source health reports in `exports/`. Source health counts filings and notices, not verified earnings calls. No transcripts are published. Eleven additional US registrants are configured; verify source health and issuer identity after the first run. Manual runs can override the start date.
