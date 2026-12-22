"""
Score postings in raw_jobs and write results to job_scores.

Usage:
    python score_jobs.py            # score anything not yet scored
    python score_jobs.py --rescore  # rescore everything (after editing config.py)

This is deliberately simple and transparent -- keyword overlap against your
stack, a title-based junior/senior signal, a regex scan for "X years of
experience" requirements, a location check, and a staleness flag. No LLM call,
no black box. You can see exactly why something scored the way it did, which
matters more than a fancier model here.

Every run also:
  - refreshes is_stale for all postings (staleness changes as days pass), and
  - marks cross-site duplicates (the same job scraped from Indeed + Glassdoor,
    often under different company names) via job_scores.duplicate_of.
"""

import os
import re
import sys
from collections import defaultdict
from datetime import date, timedelta

import psycopg2
from psycopg2.extras import execute_values
from dotenv import load_dotenv # type:ignore

from config import (
    STACK_KEYWORDS,
    STACK_SCORE_CAP,
    TITLE_ROLE_TERMS,
    OFF_TARGET_PENALTY,
    TITLE_EXCLUDE_TERMS,
    TITLE_EXCLUDE_PENALTY,
    YEARS_SOFT_LIMIT,
    YEARS_PENALTY_PER_YEAR,
    YEARS_PENALTY_CAP,
    GRAD_FRIENDLY_PATTERN,
    GRAD_FRIENDLY_BONUS,
    JUNIOR_TITLE_TERMS,
    SENIOR_TITLE_TERMS,
    TITLE_BONUS,
    SENIORITY_PENALTY,
    MAX_YEARS_FOR_JUNIOR,
    STALE_DAYS,
    LOCAL_STATES,
)

load_dotenv()

DATABASE_URL = os.environ.get("DATABASE_URL")
if not DATABASE_URL:
    sys.exit("DATABASE_URL not set. Add it to your environment or a .env file.")


# --- Matching helpers ---------------------------------------------------------

def _term_regex(terms, suffix=""):
    parts = "|".join(re.escape(t.strip()) for t in terms)
    return re.compile(rf"(?<![a-z0-9])(?:{parts}){suffix}(?![a-z0-9])", re.IGNORECASE)


# Stack keywords are whole words with an optional plural / "-ing": "data
# engineer" hits "data engineering" and "dashboard" hits "dashboards", but
# "git" doesn't hit "digital" and "excel" doesn't hit "excellent".
STACK_PATTERNS = {kw: _term_regex([kw], suffix=r"(?:s|ing)?") for kw in STACK_KEYWORDS}
TITLE_ROLE_PATTERNS = {t: _term_regex([t], suffix=r"(?:s|ing)?") for t in TITLE_ROLE_TERMS}
TITLE_EXCLUDE_RE = _term_regex(TITLE_EXCLUDE_TERMS)
GRAD_FRIENDLY_RE = re.compile(GRAD_FRIENDLY_PATTERN, re.IGNORECASE)
JUNIOR_TITLE_RE = _term_regex(JUNIOR_TITLE_TERMS)
SENIOR_TITLE_RE = _term_regex(SENIOR_TITLE_TERMS)

# "3+ years", "2-4 years", "1 to 3 yrs". For ranges we take the lower bound.
YEARS_RE = re.compile(
    r"(?<![\d.$])(\d{1,2})\s*\+?\s*(?:(?:-|–|—|to)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b",
    re.IGNORECASE,
)
# A years figure only counts if it reads like an experience requirement...
YEARS_EXPERIENCE_CONTEXT = re.compile(r"experience", re.IGNORECASE)
YEARS_FOLLOWED_BY = re.compile(
    r"^['’]?\s*(?:of\s+)?(?:\w+\s+){0,2}?(?:in|with|working|as|building|developing|"
    r"designing|using|professional|hands-on|relevant|related|industry)\b",
    re.IGNORECASE,
)
# ...and not like company history or benefits.
YEARS_EXCLUDE = re.compile(
    r"^['’]?\s*(?:of\s+)?(?:success|history|service|business|operation|growth|"
    r"excellence|old|ago|age|tenure|anniversary|of age|in business(?!\s+(?:intelligence|analy)))",
    re.IGNORECASE,
)
MAX_PLAUSIBLE_YEARS = 15

US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL",
    "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT",
    "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI",
    "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC",
}
US_COUNTRY_RE = re.compile(r"(?:^|,)\s*(?:US|USA|United States(?: of America)?)\s*$", re.IGNORECASE)
LOCAL_STATES_SET = {s.upper() for s in LOCAL_STATES}


def score_stack(text: str) -> int:
    raw = sum(STACK_KEYWORDS[kw] for kw, pat in STACK_PATTERNS.items() if pat.search(text))
    return min(raw, STACK_SCORE_CAP)


def title_relevance(title: str) -> int:
    t = title or ""
    if TITLE_EXCLUDE_RE.search(t):
        return TITLE_EXCLUDE_PENALTY
    best = max((pts for term, pts in TITLE_ROLE_TERMS.items()
                if TITLE_ROLE_PATTERNS[term].search(t)), default=0)
    return best if best else OFF_TARGET_PENALTY


def title_signal(title: str) -> tuple:
    t = title or ""
    penalty = SENIORITY_PENALTY if SENIOR_TITLE_RE.search(t) else 0
    # "Associate Director" is not a junior role
    bonus = TITLE_BONUS if JUNIOR_TITLE_RE.search(t) and not penalty else 0
    return bonus, penalty


def years_penalty(years: int) -> int:
    over = max(0, years - YEARS_SOFT_LIMIT)
    return max(YEARS_PENALTY_CAP, over * YEARS_PENALTY_PER_YEAR)


def years_required(text: str) -> int:
    found = []
    for m in YEARS_RE.finditer(text or ""):
        n = int(m.group(1))
        if n > MAX_PLAUSIBLE_YEARS:
            continue
        after = text[m.end():m.end() + 80]
        before = text[max(0, m.start() - 80):m.start()]
        if YEARS_EXCLUDE.match(after):
            continue
        # keep the context window on the same line / sentence
        after_clause = re.split(r"[\n.;]", after, maxsplit=1)[0]
        before_clause = re.split(r"[\n.;]", before)[-1]
        if (YEARS_EXPERIENCE_CONTEXT.search(after_clause)
                or YEARS_EXPERIENCE_CONTEXT.search(before_clause)
                or YEARS_FOLLOWED_BY.match(after)):
            found.append(n)
    return max(found) if found else 0


def us_state(location: str):
    """Return the 2-letter state for a US location string, 'US' if US with no
    state, or None if it isn't recognisably US."""
    parts = [p.strip() for p in (location or "").split(",") if p.strip()]
    if not parts:
        return None
    if US_COUNTRY_RE.search(location):
        parts = parts[:-1]
        for p in reversed(parts):
            if p.upper() in US_STATES:
                return p.upper()
        return "US"
    if parts[-1].upper() in US_STATES:
        return parts[-1].upper()
    if "milwaukee" in location.lower():
        return "WI"
    return None


def is_out_of_area(location, is_remote) -> bool:
    loc = (location or "").strip()
    if not loc:
        # No location: these come from US job boards' remote searches.
        return False
    state = us_state(loc)
    if state is None:
        return True  # non-US
    remote = bool(is_remote) or "remote" in loc.lower()
    return not (remote or state in LOCAL_STATES_SET)


def score_row(job_id, title, description, date_posted, location, is_remote):
    description = description or ""
    stack = score_stack(description)
    relevance = title_relevance(title)
    t_bonus, s_penalty = title_signal(title)
    years = years_required(description)

    is_junior_title = t_bonus > 0
    mismatch = is_junior_title and years > MAX_YEARS_FOR_JUNIOR

    is_stale = False
    if date_posted:
        is_stale = (date.today() - date_posted) > timedelta(days=STALE_DAYS)

    if mismatch:
        y_penalty = -10  # title says junior, description says otherwise
    else:
        y_penalty = years_penalty(years)

    grad_friendly = bool(GRAD_FRIENDLY_RE.search(description))

    total = stack + relevance + t_bonus + s_penalty + y_penalty
    if grad_friendly:
        total += GRAD_FRIENDLY_BONUS

    out_of_area = is_out_of_area(location, is_remote)

    return (job_id, stack, t_bonus, s_penalty, years, mismatch, is_stale, total, out_of_area,
            relevance, y_penalty, not description.strip(), grad_friendly)


# --- Duplicate detection --------------------------------------------------------

COMPANY_STOPWORDS = {
    "inc", "llc", "ltd", "corp", "corporation", "company", "co", "the", "of", "and",
    "group", "holdings", "international", "services", "service", "solutions",
    "technologies", "technology", "university", "com", "us", "usa", "team",
}


def _norm_title(title):
    t = (title or "").lower()
    t = re.sub(r"\(.*?\)", " ", t)
    t = re.sub(r"\b(remote|hybrid|on-?site)\b", " ", t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return " ".join(t.split())


def _place_key(location, is_remote):
    loc = (location or "").lower()
    if is_remote or not loc or "remote" in loc:
        return "remote"
    return loc.split(",")[0].strip()


def _company_tokens(company):
    toks = re.findall(r"[a-z0-9]+", (company or "").lower())
    return {t for t in toks if t not in COMPANY_STOPWORDS and len(t) > 1}


def _words(text):
    return set(re.findall(r"[a-z0-9]{3,}", (text or "").lower()))


def _is_duplicate(a, b):
    if a["company_toks"] & b["company_toks"]:
        return True
    wa, wb = a["words"], b["words"]
    if not wa or not wb:
        return False
    # Overlap relative to the shorter description: sites truncate differently.
    return len(wa & wb) / min(len(wa), len(wb)) >= 0.6


def find_duplicates(cur):
    """Return {job_id: canonical_job_id} for every posting that duplicates
    another. Canonical = the most recently posted copy (reposts shouldn't
    hide behind a stale original), then the one with salary info, then the
    longest description, then the lowest id."""
    cur.execute("""
        SELECT id, title, company, location, is_remote,
               (min_amount IS NOT NULL) AS has_salary, length(coalesce(description, '')),
               date_posted
        FROM raw_jobs
    """)
    groups = defaultdict(list)
    for jid, title, company, location, is_remote, has_salary, dlen, posted in cur.fetchall():
        key = (_norm_title(title), _place_key(location, is_remote))
        groups[key].append({
            "id": jid, "company_toks": _company_tokens(company),
            "has_salary": has_salary, "dlen": dlen, "posted": posted or date.min,
        })

    candidates = [g for g in groups.values() if len(g) > 1]
    ids = [j["id"] for g in candidates for j in g]
    if not ids:
        return {}
    cur.execute("SELECT id, description FROM raw_jobs WHERE id = ANY(%s)", (ids,))
    words = {jid: _words(d) for jid, d in cur.fetchall()}

    dup_of = {}
    for group in candidates:
        for j in group:
            j["words"] = words.get(j["id"], set())
        # union-find over pairwise matches
        parent = {j["id"]: j["id"] for j in group}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if find(a["id"]) != find(b["id"]) and _is_duplicate(a, b):
                    parent[find(a["id"])] = find(b["id"])

        clusters = defaultdict(list)
        for j in group:
            clusters[find(j["id"])].append(j)
        for members in clusters.values():
            if len(members) < 2:
                continue
            best = max(members, key=lambda j: (j["posted"], j["has_salary"], j["dlen"], -j["id"]))
            for j in members:
                if j["id"] != best["id"]:
                    dup_of[j["id"]] = best["id"]
    return dup_of


# --- SQL --------------------------------------------------------------------------

FETCH_SQL = """
SELECT r.id, r.title, r.description, r.date_posted, r.location, r.is_remote
FROM raw_jobs r
LEFT JOIN job_scores s ON s.job_id = r.id
{where}
"""

UPSERT_SCORE_SQL = """
INSERT INTO job_scores (
    job_id, stack_score, title_bonus, seniority_penalty,
    years_required, experience_mismatch, is_stale, total_score, out_of_area,
    title_relevance, years_penalty, no_description, grad_friendly
)
VALUES %s
ON CONFLICT (job_id) DO UPDATE SET
    stack_score = EXCLUDED.stack_score,
    title_bonus = EXCLUDED.title_bonus,
    seniority_penalty = EXCLUDED.seniority_penalty,
    years_required = EXCLUDED.years_required,
    experience_mismatch = EXCLUDED.experience_mismatch,
    is_stale = EXCLUDED.is_stale,
    total_score = EXCLUDED.total_score,
    out_of_area = EXCLUDED.out_of_area,
    title_relevance = EXCLUDED.title_relevance,
    years_penalty = EXCLUDED.years_penalty,
    no_description = EXCLUDED.no_description,
    grad_friendly = EXCLUDED.grad_friendly,
    scored_at = now()
"""

REFRESH_STALE_SQL = """
UPDATE job_scores s
-- no posted date (common on LinkedIn): fall back to when we first scraped it
SET is_stale = (COALESCE(r.date_posted, r.first_scraped_at::date) < current_date - %s)
FROM raw_jobs r
WHERE r.id = s.job_id
"""


def run(rescore: bool = False):
    conn = psycopg2.connect(DATABASE_URL)
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(FETCH_SQL.format(where="" if rescore else
                    # new rows, plus rows whose description was backfilled since
                    "WHERE s.job_id IS NULL OR (s.no_description AND coalesce(r.description, '') <> '')"))
                rows = cur.fetchall()
                scored = [score_row(*row) for row in rows]
                if scored:
                    execute_values(cur, UPSERT_SCORE_SQL, scored)

                cur.execute(REFRESH_STALE_SQL, (STALE_DAYS,))

                dup_of = find_duplicates(cur)
                cur.execute("UPDATE job_scores SET duplicate_of = NULL WHERE duplicate_of IS NOT NULL")
                if dup_of:
                    execute_values(cur, """
                        UPDATE job_scores s SET duplicate_of = v.canon
                        FROM (VALUES %s) AS v(job_id, canon)
                        WHERE s.job_id = v.job_id
                    """, list(dup_of.items()))

        print(f"Scored {len(scored)} postings"
              f"{' (full rescore)' if rescore else ''}; "
              f"refreshed staleness; {len(dup_of)} marked as duplicates.")
    finally:
        conn.close()


if __name__ == "__main__":
    run(rescore="--rescore" in sys.argv[1:])
