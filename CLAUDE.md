# CLAUDE.md

Personal job-triage pipeline: JobSpy scrapes postings, Postgres (Neon) stores them, and a scorer ranks them into the `job_review_queue` view. The target is new-grad data roles (data/analytics engineer, data/BI/reporting analyst) in the Milwaukee area or remote. The README covers setup and SQL snippets.

## Commands

- `uv run python scrape_jobs.py`: scrape every search in `config.py`. 13 searches take about 5–10 minutes, and rows are written to the DB only at the end.
- `uv run python score_jobs.py`: score new rows, plus rows whose description was backfilled.
- `uv run python score_jobs.py --rescore`: rescore everything. Run it after any `config.py` change.
- `./vpn_run_pipeline.sh`: the full run (scrape + score) with Proton VPN dropped and then reconnected.

## Where to tune

Everything lives in `config.py`: searches, sites, stack keywords, title terms, caps, penalties, and the grad-friendly pattern. Edit there, not in the scripts.

## How the score is built

total = stack + title relevance + junior bonus + senior penalty + years penalty + grad bonus

- **Stack**: keyword hits in the description, whole words with an optional plural or "-ing" ending. Capped at `STACK_SCORE_CAP` (28).
- **Title relevance**: the best single match from `TITLE_ROLE_TERMS`, not a sum. No match gives `OFF_TARGET_PENALTY`, and an exclude term gives `TITLE_EXCLUDE_PENALTY`.
- **Junior bonus**: skipped when the title also has a senior term ("Associate Director").
- **Years penalty**: −2 per required year above 3, capped at −10, for any title. A junior title asking for more than 2 years gets −10 and `experience_mismatch` instead. Year ranges count their low end ("3–8" = 3).
- **Grad bonus**: +6 and `grad_friendly` when the description says internships, projects, or coursework count, or names new grad, entry-level, or 0–2 years.

## Schema changes

- `schema.sql` must stay idempotent: use `ADD COLUMN IF NOT EXISTS`.
- `job_review_queue` uses `CREATE OR REPLACE VIEW`, which can only add columns at the end.
- Re-run `schema.sql` against the DB after editing it.

## Database access

- Load `DATABASE_URL` with dotenv inside a script. Never print it, and never read `.env` directly.
- If DB calls time out, check `protonvpn status` first. Proton exits break the Postgres TLS handshake to Neon.

## Known limits (accepted on purpose)

- LinkedIn rate-limits (429). Missing descriptions are filled in on later runs and flagged `no_description` until then.
- LinkedIn ignores the remote filter, so remote coverage comes mostly from Indeed and Glassdoor.
- Google was removed from `SITES` because JobSpy's Google scraper returns nothing.
- Indeed and Glassdoor list remote jobs under the company's home city. Check the posting before trusting the remote flag.
- Postings with no `date_posted` use `first_scraped_at` to decide staleness.

## Judging fit

- The user is a new grad. A role asking for 2+ years with no "internships/projects count" language is a stretch.
- Analyst titles (reporting, operations, business, finance) often hide data work. Judge them by the description's stack, not the title.
- Keep `TITLE_EXCLUDE_TERMS` narrow: "Sales Data Analyst" and "Clinical Data Analyst" are targets, not noise.

## Git

- Commit messages use `[type] description` (`[feat] ...`, `[fix] ...`, `[chore] ...`): short, no long bodies.
- Work happens on `main`. Push when asked.
