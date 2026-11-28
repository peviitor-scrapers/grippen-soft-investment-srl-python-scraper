#!/usr/bin/env python3
"""Scraper pentru GRIPPEN SOFT INVESTMENT SRL (CIF 26978480) - peviitor.ro.

Sursa: API-ul WordPress public al 9to5.ro:
`https://www.9to5.ro/wp-json/wp/v2/job-listings?search=GRIPPEN&per_page=100`.
Fiecare anunț e validat pe pagina publică prin JSON-LD `JobPosting`: angajatorul
trebuie să fie GRIPPEN SOFT INVESTMENT SRL, iar data publicării să fie de cel mult
180 de zile. `robots.txt` permite citirea paginilor (`Disallow: /wp-admin/`).

Înainte de scraper am verificat pe peviitor:
  - `/v1/scraper/jobs/?cif=26978480` -> 404 (0 joburi);
  - `/v1/search/?company=GRIPPEN%20SOFT%20INVESTMENT%20SRL` -> 404 (0 joburi);
  - `/v1/firme/company/?cif=26978480` -> fără `scraperFile`.
Deci nu dublăm niciun scraper existent (FLOROMIN e altă firmă, filtrul e după
angajator, iar pe 9to5.ro nu există runner central).

Reguli respectate:
  - numai GET public către sursă, cu retry pentru erori temporare;
  - GDPR: nu citim și nu salvăm date de contact, CV-uri sau aplicări;
  - anti-dublare: înainte de upload verificăm URL-urile deja prezente în peviitor;
  - dry-run implicit, `--upload` explicit.

Rulare:
    python scraper.py            # dry run, nimic nu se trimite
    python scraper.py --upload   # trimite joburile către peviitor
"""

import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

CIF = "26978480"
COMPANY = "GRIPPEN SOFT INVESTMENT SRL"
API_URL = "https://www.9to5.ro/wp-json/wp/v2/job-listings?search=GRIPPEN&per_page=100"
PEVIITOR_SEARCH_URL = "https://api.peviitor.ro/v1/scraper/jobs/?cif=26978480"
UPLOAD_URL = "https://api.peviitor.ro/v1/scraper/jobs/upload/"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 "
              "(compatible; peviitor-grippen-scraper)")
FRESH_DAYS = 180
RETRYABLE = (403, 408, 425, 429, 500, 502, 503, 504)

ACCEPTED_EMPLOYERS = (
    "GRIPPEN SOFT INVESTMENT SRL",
    "GRIPPEN SOFT INVESTMENT",
    "SC GRIPPEN SOFT INVESTMENT SRL",
)
LOCALITY_FIXES = {
    "Voluntari": "Voluntari",
    "VOLUNTARI": "Voluntari",
    "Mun. Voluntari": "Voluntari",
    "MUNICIPIUL VOLUNTARI": "Voluntari",
}
JSONLD_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.S | re.I,
)
TAG_RE = re.compile(r"<[^>]+>")
DIACRITICS = str.maketrans({
    "Ă": "A", "ă": "A", "Â": "A", "â": "A", "Î": "I", "î": "I",
    "Ș": "S", "ș": "S", "Ş": "S", "ş": "S", "Ț": "T", "ț": "T",
    "Ţ": "T", "ţ": "T",
})


def fetch_text(url, attempts=5):
    """Download a public page/API response; retry transient HTTP/network errors.

    Cloudflare returns 403 intermittently for GitHub Actions IPs (the same URL
    answers 200 a minute later), so 403 is retried with a longer pause.
    """
    last = None
    for attempt in range(1, attempts + 1):
        request = urllib.request.Request(url, headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json,text/html;q=0.9,*/*;q=0.8",
        })
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                return response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code not in RETRYABLE or attempt == attempts:
                raise
        except Exception as exc:
            last = exc
            if attempt == attempts:
                raise
        delay = (15 * attempt
                 if isinstance(last, urllib.error.HTTPError) and last.code == 403
                 else 2 ** attempt)
        print(f"Încercarea {attempt}/{attempts} eșuată pentru {url}: {last}; "
              f"reîncerc în {delay}s...")
        time.sleep(delay)
    raise last


def clean_text(value):
    """Strip HTML tags, decode entities and collapse whitespace."""
    if not isinstance(value, str):
        return ""
    return " ".join(html.unescape(TAG_RE.sub(" ", value)).split())


def normalize_company(value):
    """'SC GRIPPEN SOFT INVESTMENT SRL' -> 'GRIPPENSOFTINVESTMENT'."""
    text = clean_text(value).upper().translate(DIACRITICS)
    text = re.sub(r"[^A-Z0-9]+", " ", text).strip()
    text = re.sub(r"^(SC|S C)\s+", "", text)
    text = re.sub(r"\s+(SRL|S R L|SR L)$", "", text)
    return re.sub(r"\s+", "", text)


def normalize_locality(raw):
    """Keep the ANAF spelling for the known locality."""
    locality = clean_text(raw).split(",")[0].strip()
    return LOCALITY_FIXES.get(locality, locality)


def wp_jobs():
    """Return the public WordPress job-listings collection for this company."""
    raw = fetch_text(API_URL)
    start = raw.lstrip()[:1]
    if start not in ("[", "{"):
        raise RuntimeError(
            f"Răspuns neașteptat de la 9to5.ro (așteptam JSON, am primit {start!r}): "
            f"{raw[:300]!r}"
        )
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise RuntimeError(f"JSON invalid de la 9to5.ro: {exc}; răspuns: {raw[:300]!r}") from exc
    return data if isinstance(data, list) else []


def existing_urls():
    """Return job URLs already present in peviitor, so the workflow never duplicates."""
    try:
        raw = fetch_text(PEVIITOR_SEARCH_URL)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return set()
        raise RuntimeError(f"Nu pot verifica anti-dublare în peviitor: HTTP {exc.code}") from exc
    docs = []
    if raw:
        start = min([i for i in (raw.find("["), raw.find("{")) if i >= 0] or [-1])
        if start >= 0:
            try:
                parsed = json.loads(raw[start:])
                if isinstance(parsed, list):
                    docs = parsed
                elif isinstance(parsed, dict):
                    docs = (parsed.get("response") or {}).get("docs") or parsed.get("data") or []
            except ValueError:
                docs = []
    return {clean_text(doc.get("url")) for doc in docs
            if isinstance(doc, dict) and clean_text(doc.get("url"))}


def find_jobposting(page_html):
    """Return the first JobPosting JSON-LD object from a public job page."""
    for raw in JSONLD_RE.findall(page_html):
        try:
            block = json.loads(html.unescape(raw.strip()))
        except (ValueError, TypeError):
            continue
        candidates = block.get("@graph") if isinstance(block, dict) else None
        if isinstance(candidates, list):
            for item in candidates:
                if isinstance(item, dict) and item.get("@type") == "JobPosting":
                    return item
        elif isinstance(block, dict) and block.get("@type") == "JobPosting":
            return block
    return {}


def named_value(value):
    """Accept both JSON-LD strings and objects with a `name` field."""
    if isinstance(value, dict):
        value = value.get("name", "")
    return clean_text(value)


def parse_job(posting, fallback_url=""):
    """Extract the peviitor-relevant fields from a JobPosting object."""
    location = posting.get("jobLocation") or {}
    if isinstance(location, list):
        location = location[0] if location else {}
    if not isinstance(location, dict):
        location = {}
    address = location.get("address") or {}
    if not isinstance(address, dict):
        address = {}
    return {
        "url": clean_text(posting.get("url") or fallback_url),
        "title": clean_text(posting.get("title", "")),
        "posted": clean_text(posting.get("datePosted", ""))[:10],
        "valid_through": clean_text(posting.get("validThrough", ""))[:10],
        "employer": named_value(posting.get("hiringOrganization")),
        "locality": normalize_locality(address.get("addressLocality")),
    }


def is_target_job(job):
    """Only accept postings whose hiring organization is GRIPPEN SOFT INVESTMENT SRL."""
    accepted = {normalize_company(name) for name in ACCEPTED_EMPLOYERS}
    return normalize_company(job.get("employer", "")) in accepted


def is_fresh(job, today=None):
    """Only jobs posted in the last 180 days and not expired may be uploaded."""
    today = today or date.today()
    try:
        posted = date.fromisoformat(job.get("posted", ""))
    except ValueError:
        return False
    if not timedelta(days=0) <= today - posted <= timedelta(days=FRESH_DAYS):
        return False
    if job.get("valid_through"):
        try:
            if date.fromisoformat(job["valid_through"]) < today:
                return False
        except ValueError:
            return False
    return True


def build_job(job):
    """Convert one 9to5.ro job into the peviitor JSON format (no personal data)."""
    return {
        "url": job["url"],
        "title": job["title"],
        "company": COMPANY,
        "cif": CIF,
        "location": [job["locality"]],
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": "scraped",
    }


def upload(jobs):
    """Send the jobs to peviitor and return the API's answer."""
    body = json.dumps(jobs, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        UPLOAD_URL,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8")


def main():
    listings = wp_jobs()
    target = []
    broken = 0
    for listing in listings:
        link = clean_text(listing.get("link", ""))
        if not link:
            broken += 1
            continue
        try:
            page = fetch_text(link)
        except Exception as exc:  # pragma: no cover - retea
            print("EROARE la citirea jobului:", link, exc)
            broken += 1
            continue
        posting = find_jobposting(page)
        job = parse_job(posting, link)
        if not job["url"] or not job["title"]:
            broken += 1
            continue
        if is_target_job(job):
            target.append(job)

    today = date.today()
    fresh = [job for job in target if is_fresh(job, today)]
    stale = [job for job in target if not is_fresh(job, today)]

    existing = existing_urls() if "--upload" in sys.argv else set()
    duplicate_urls = [job["url"] for job in fresh if job["url"] in existing]
    fresh = [job for job in fresh if job["url"] not in existing]
    peviitor_jobs = [build_job(job) for job in fresh]

    print(f"Sursa: {API_URL}")
    print(f"Anunțuri în colecția WordPress: {len(listings)}")
    print(f"Joburi ale entității {COMPANY} (CIF {CIF}): {len(target)}")
    print(f"Pagini cu structură necunoscută: {broken}")
    print(f"Proaspete (<= {FRESH_DAYS} zile): {len(fresh)} | Mai vechi: {len(stale)}")
    if "--upload" in sys.argv:
        print(f"Deja în peviitor (nu se reîncarcă): {len(duplicate_urls)}")

    if stale:
        print("\nJoburi mai vechi de 180 de zile (nu se încarcă):")
        for job in stale:
            print(f"  - {job['title']} | {job['locality']} | publicat {job['posted']}")

    print("\nJSON pentru peviitor:")
    print(json.dumps(peviitor_jobs, indent=2, ensure_ascii=False))

    if "--upload" in sys.argv:
        if peviitor_jobs:
            print("Uploading...")
            print(upload(peviitor_jobs))
        else:
            print("No valid jobs - nothing to upload.")
    else:
        print("DRY RUN - nothing was sent. Run with --upload to send the jobs.")


if __name__ == "__main__":
    main()
