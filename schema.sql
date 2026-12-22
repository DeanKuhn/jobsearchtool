-- Job search pipeline schema
-- Run once against your Neon (or any Postgres) database:
--   psql $DATABASE_URL -f schema.sql

CREATE TABLE IF NOT EXISTS raw_jobs (
    id                  SERIAL PRIMARY KEY,
    job_url             TEXT UNIQUE NOT NULL,
    site                TEXT,               -- linkedin, indeed, glassdoor, google, zip_recruiter
    title               TEXT,
    company             TEXT,
    location            TEXT,
    is_remote           BOOLEAN,
    job_type            TEXT,               -- fulltime, parttime, internship, contract
    date_posted         DATE,
    min_amount          NUMERIC,
    max_amount          NUMERIC,
    salary_interval      TEXT,
    description         TEXT,
    search_term         TEXT,               -- which query pulled this in
    search_location      TEXT,
    first_scraped_at    TIMESTAMPTZ DEFAULT now(),
    last_seen_at        TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS job_scores (
    job_id                  INTEGER PRIMARY KEY REFERENCES raw_jobs(id) ON DELETE CASCADE,
    stack_score             INTEGER,        -- keyword overlap with your tech stack
    title_bonus              INTEGER,        -- junior/entry/associate signal
    seniority_penalty        INTEGER,        -- senior/staff/lead/principal signal
    years_required           INTEGER,        -- max years-of-experience figure found in description, if any
    experience_mismatch      BOOLEAN,        -- "junior" title but 3+ years required
    is_stale                BOOLEAN,        -- posted 30+ days ago
    total_score              INTEGER,
    scored_at                TIMESTAMPTZ DEFAULT now()
);

-- Added later; safe to re-run against an existing database.
ALTER TABLE job_scores ADD COLUMN IF NOT EXISTS out_of_area BOOLEAN;   -- non-US, or on-site outside LOCAL_STATES
ALTER TABLE job_scores ADD COLUMN IF NOT EXISTS duplicate_of INTEGER   -- same job scraped from another site
    REFERENCES raw_jobs(id) ON DELETE SET NULL;
ALTER TABLE job_scores ADD COLUMN IF NOT EXISTS title_relevance INTEGER;  -- how on-target the title is
ALTER TABLE job_scores ADD COLUMN IF NOT EXISTS years_penalty INTEGER;    -- years-of-experience penalty (any title)
ALTER TABLE job_scores ADD COLUMN IF NOT EXISTS no_description BOOLEAN;   -- scored on title alone
ALTER TABLE job_scores ADD COLUMN IF NOT EXISTS grad_friendly BOOLEAN;    -- internships / projects count, or new-grad role

CREATE TABLE IF NOT EXISTS job_status (
    job_id      INTEGER PRIMARY KEY REFERENCES raw_jobs(id) ON DELETE CASCADE,
    status      TEXT DEFAULT 'new',   -- new, reviewing, applied, skipped, rejected, interview
    notes       TEXT,
    updated_at  TIMESTAMPTZ DEFAULT now()
);

-- Convenience view: everything you'd actually want to triage, best matches first.
-- Hides out-of-area postings, cross-site duplicates, and stale (30+ day) postings.
CREATE OR REPLACE VIEW job_review_queue AS
SELECT
    r.id,
    r.title,
    r.company,
    r.location,
    r.is_remote,
    r.date_posted,
    r.site,
    r.job_url,
    s.total_score,
    s.experience_mismatch,
    s.is_stale,
    COALESCE(st.status, 'new') AS status,
    -- appended (CREATE OR REPLACE VIEW can only add columns at the end)
    s.stack_score,
    s.title_relevance,
    s.years_required,
    s.no_description,
    s.grad_friendly
FROM raw_jobs r
JOIN job_scores s ON s.job_id = r.id
LEFT JOIN job_status st ON st.job_id = r.id
WHERE COALESCE(st.status, 'new') = 'new'
  AND NOT COALESCE(s.out_of_area, false)
  AND s.duplicate_of IS NULL
  AND NOT COALESCE(s.is_stale, false)
ORDER BY s.total_score DESC, r.date_posted DESC;
