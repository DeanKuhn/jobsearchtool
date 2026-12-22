"""
Search and scoring configuration. Edit this file, not the pipeline scripts,
when you want to change what gets scraped or how it gets scored.
"""

# --- What to search for -----------------------------------------------------
# Each (search_term, location) pair becomes one JobSpy query.
# Keep queries specific -- broad terms like "data" pull too much noise.
# "Remote" is special-cased in scrape_jobs.py: it searches the whole US with
# the boards' remote filter on, instead of treating "Remote" as a place name.
SEARCHES = [
    ("junior data engineer", "Milwaukee, WI"),
    ("data engineer", "Milwaukee, WI"),
    ("analytics engineer", "Milwaukee, WI"),
    ("data analyst", "Milwaukee, WI"),
    # Analyst titles where data/reporting work often hides. The generic ones
    # (operations / business analyst) are noisy, so they're local-only and the
    # scorer leans on the description's stack hits to sort them.
    ("reporting analyst", "Milwaukee, WI"),
    ("business intelligence analyst", "Milwaukee, WI"),
    ("operations analyst", "Milwaukee, WI"),
    ("business analyst", "Milwaukee, WI"),
    ("junior data engineer", "Remote"),
    ("analytics engineer", "Remote"),
    ("data analyst", "Remote"),
    ("reporting analyst", "Remote"),
    ("business intelligence analyst", "Remote"),
]

SITES = ["indeed", "linkedin", "glassdoor"]  # google dropped: JobSpy's Google scraper returns nothing
RESULTS_WANTED_PER_SEARCH = 40
HOURS_OLD = 24 * 14  # only pull postings from the last 14 days

# --- Scoring ------------------------------------------------------------
# Keyword -> point value. Matched case-insensitively against the job description,
# as whole words with an optional plural / "-ing" ("dashboards", "data
# engineering"), so "excel" no longer matches "excellent".
STACK_KEYWORDS = {
    "python": 3,
    "sql": 3,
    "postgres": 2,
    "snowflake": 3,
    "dbt": 3,
    "power bi": 3,
    "powerbi": 3,
    "airflow": 2,
    "pyspark": 2,
    "databricks": 2,
    "aws": 2,
    "docker": 1,
    "fastapi": 1,
    "etl": 2,
    "elt": 2,
    "data warehouse": 2,
    "data pipeline": 2,
    "analytics engineer": 3,
    "data engineer": 2,
    "git": 1,
    "ci/cd": 1,
    # analyst-side signals, so BI / data analyst roles aren't buried
    "data analyst": 2,
    "business intelligence": 2,
    "tableau": 2,
    "looker": 2,
    "dashboard": 2,
    "data visualization": 1,
    "excel": 1,
    "reporting": 1,
    "kpi": 1,
}

# Keyword-stuffed descriptions shouldn't outrank everything on volume alone.
STACK_SCORE_CAP = 28

# --- Title relevance ---------------------------------------------------------
# How on-target the *title* is. The best single match counts (not the sum), so
# "Data Analyst" scores 7, not data + analyst + data analyst. Whole-word match.
TITLE_ROLE_TERMS = {
    "analytics engineer": 8,
    "data engineer": 8,
    "etl": 7,
    "data analyst": 7,
    "bi analyst": 7,
    "bi engineer": 7,
    "bi developer": 7,
    "business intelligence": 7,
    "reporting analyst": 7,
    "sql": 7,
    "power bi": 7,
    "data analytics": 6,
    "data integration": 6,
    "data warehouse": 6,
    "reporting": 5,
    "analytics": 5,
    "insights": 4,
    "data": 3,
    "analyst": 2,   # operations / business analyst: the description has to earn it
}
# Title matches nothing above: almost certainly not a data role.
OFF_TARGET_PENALTY = -8
# Titles that contain a data-ish word but aren't the job you want.
# Keep this narrow: "Sales Data Analyst" or "Clinical Data Analyst" are exactly
# the hidden data jobs you want, so don't exclude whole departments.
TITLE_EXCLUDE_TERMS = [
    "data entry", "data center", "datacenter", "account executive",
    "nurse", "rn", "cyber", "hardware", "mechanical", "electrical",
    "controls engineer", "controls systems engineer",
]
TITLE_EXCLUDE_PENALTY = -12

# Title signals. Matched as whole words, case-insensitively ("i" matches
# "Data Analyst I" but not "AI Engineer"; "staff" doesn't match "staffing").
JUNIOR_TITLE_TERMS = [
    "junior", "jr", "entry level", "entry-level", "associate", "graduate", "grad",
    "new grad", "early career", "apprentice", "i",
]
SENIOR_TITLE_TERMS = [
    "senior", "sr", "staff", "principal", "lead", "manager", "director", "dir",
    "head of", "vp", "vice president", "chief", "architect", "iii", "iv",
]

TITLE_BONUS = 5          # not applied if the title also has a senior term ("Associate Director")
SENIORITY_PENALTY = -10

# A posting requiring more than this many years of experience is flagged as a
# mismatch against a "junior" title -- your own rule of thumb from past applications.
MAX_YEARS_FOR_JUNIOR = 2

# For every title (not just "junior" ones): each required year above this costs
# points, so a plain "Data Engineer" wanting 7 years sinks below one wanting 2.
YEARS_SOFT_LIMIT = 3
YEARS_PENALTY_PER_YEAR = -2
YEARS_PENALTY_CAP = -10

STALE_DAYS = 30

# --- New-grad friendly -------------------------------------------------------
# Descriptions that say internships / projects / coursework count, or that
# target new grads, get a bonus and the grad_friendly flag.
GRAD_FRIENDLY_PATTERN = (
    r"recent(?:ly)?\s+grad|new\s+grad|entry[- ]level|early[- ]career|"
    r"internships?,?\s+(?:co-ops?,?\s+)?(?:or|and)\s+(?:substantial\s+)?(?:hands-on\s+)?projects?|"
    r"including\s+(?:relevant\s+)?internships?|"
    r"projects?\s+(?:may|will|can)\s+be\s+considered|"
    r"(?:academic\s+)?coursework|personal\s+projects?|"
    r"\b0\s*(?:-|–|to)\s*[12]\s*(?:\+\s*)?years?"
)
GRAD_FRIENDLY_BONUS = 6

# --- Location -------------------------------------------------------------
# A posting is "in area" if it's in the US and either remote or in one of these
# states. Everything else (non-US, or on-site elsewhere in the US) is flagged
# out_of_area and dropped from job_review_queue. IL is here because the
# Milwaukee search radius reaches the North Chicago / Lake County corridor.
LOCAL_STATES = ["WI", "IL"]
