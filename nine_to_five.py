"""Acces rezilient la anunțurile 9to5.ro (REST API + fallback HTML).

API-ul WordPress public poate răspunde ocazional cu HTML (Cloudflare/502),
în special de pe IP-urile GitHub Actions. Încercăm REST de mai multe ori cu
backoff, iar dacă tot nu primim JSON, folosim pagina de căutare ``?s=`` și
extragem linkurile ``/loc-de-munca/``. Validarea finală (companie, prospețime,
expirare) rămâne în scraper, pe baza JSON-LD ``JobPosting``.
"""

import json
import re
import time
import urllib.parse
import urllib.request

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
              "AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/120.0 Safari/537.36")


def get_text(url, ua=BROWSER_UA, timeout=60):
    """GET public cu User-Agent de browser (sitele blochează UA-uri necunoscute)."""
    request = urllib.request.Request(url, headers={
        "User-Agent": ua,
        "Accept": "application/json,text/html;q=0.9,*/*;q=0.8",
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


def fetch_rows(search, api_url=None, tries=3, pause=2):
    """Întoarce rândurile WP REST ca listă; fallback pe HTML când API-ul cade."""
    api = api_url or ("https://www.9to5.ro/wp-json/wp/v2/job-listings?search="
                      + urllib.parse.quote(search) + "&per_page=100")
    last_error = ""
    for attempt in range(tries):
        try:
            data = json.loads(get_text(api))
            if isinstance(data, list):
                return data
            last_error = f"JSON de tip {type(data).__name__}"
        except Exception as exc:  # noqa: BLE001 - diagnostic în log
            last_error = f"{type(exc).__name__}: {exc}"
        if attempt + 1 < tries:
            time.sleep(pause * (attempt + 1))

    print(f"[9to5] REST indisponibil ({last_error}); fallback pe HTML ?s={search}")
    html = get_text("https://www.9to5.ro/?s=" + urllib.parse.quote_plus(search))
    urls = list(dict.fromkeys(re.findall(
        r'href="(https://www\.9to5\.ro/loc-de-munca/[^"#?]+)"', html)))
    print(f"[9to5] fallback HTML: {len(urls)} linkuri de anunț")
    return [{"link": url, "status": "publish"} for url in urls]


def fetch_job_urls(search, api_url=None, tries=3, pause=2):
    """Linkurile anunțurilor publicate (pentru scraperul fără ANOFM)."""
    return [row["link"] for row in fetch_rows(search, api_url, tries, pause)
            if row.get("status") == "publish" and row.get("link")]
