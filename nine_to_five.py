"""Acces rezilient la anunțurile 9to5.ro (REST API + fallback HTML).

API-ul WordPress public și pagina de căutare pot răspunde 403/HTML pe
IP-urile GitHub Actions (Cloudflare). Încercăm REST de mai multe ori cu
backoff și UA de browser, apoi pagina ``?s=``. Dacă ambele sunt blocate,
returnăm lista goală **cu un avertisment în log**, ca workflow-ul să nu
pice și să continue cu celelalte surse (ex. ANOFM).
"""

import json
import re
import time
import urllib.parse
import urllib.request

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
              "AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/120.0 Safari/537.36")
HEADERS = {
    "User-Agent": BROWSER_UA,
    "Accept": "application/json,text/html;q=0.9,*/*;q=0.8",
    "Accept-Language": "ro-RO,ro;q=0.9,en;q=0.8",
    "Referer": "https://www.9to5.ro/",
}


def get_text(url, ua=BROWSER_UA, timeout=60):
    """GET public cu antete de browser (sitele blochează UA-uri necunoscute)."""
    headers = dict(HEADERS, **{"User-Agent": ua})
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


def fetch_rows(search, api_url=None, tries=3, pause=2):
    """Rândurile WP REST; fallback HTML; listă goală dacă sursa e blocată."""
    api = api_url or ("https://www.9to5.ro/wp-json/wp/v2/job-listings?search="
                      + urllib.parse.quote(search) + "&per_page=100")
    errors = []
    for attempt in range(tries):
        try:
            data = json.loads(get_text(api))
            if isinstance(data, list):
                return data
            errors.append(f"JSON de tip {type(data).__name__}")
        except Exception as exc:  # noqa: BLE001 - diagnostic în log
            errors.append(f"{type(exc).__name__}: {exc}")
        if attempt + 1 < tries:
            time.sleep(pause * (attempt + 1))

    print(f"[9to5] REST indisponibil ({errors[-1]}); încerc pagina ?s={search}")
    html = ""
    for attempt in range(2):
        try:
            html = get_text("https://www.9to5.ro/?s=" + urllib.parse.quote_plus(search))
            break
        except Exception as exc:  # noqa: BLE001 - blocare pe IP de runner
            errors.append(f"HTML {type(exc).__name__}: {exc}")
            if attempt == 0:
                time.sleep(pause)

    if not html:
        print(f"[9to5] ATENȚIE: sursa e blocată ({errors[-1]}); "
              f"continu fără anunțurile 9to5.ro. "
              f"Verifică manual https://www.9to5.ro/?s={urllib.parse.quote_plus(search)}")
        return []

    urls = list(dict.fromkeys(re.findall(
        r'href="(https://www\.9to5\.ro/loc-de-munca/[^"#?]+)"', html)))
    print(f"[9to5] fallback HTML: {len(urls)} linkuri de anunț")
    return [{"link": url, "status": "publish"} for url in urls]


def fetch_job_urls(search, api_url=None, tries=3, pause=2):
    """Linkurile anunțurilor publicate (pentru scraperul fără ANOFM)."""
    return [row["link"] for row in fetch_rows(search, api_url, tries, pause)
            if row.get("status") == "publish" and row.get("link")]
