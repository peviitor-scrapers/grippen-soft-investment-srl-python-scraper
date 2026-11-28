# GRIPPEN SOFT INVESTMENT SRL — scraper peviitor.ro

Sursă publică: [9to5.ro](https://www.9to5.ro/companie/grippen-soft-investment-srl/), prin API-ul
WordPress public `https://www.9to5.ro/wp-json/wp/v2/job-listings?search=GRIPPEN&per_page=100`.
Fiecare anunț e validat pe pagina lui prin JSON-LD `JobPosting`; `robots.txt` permite
citirea paginilor (doar `/wp-admin/` e interzis).

## Verificări înainte de scraper

- ANAF: `26978480` — GRIPPEN SOFT INVESTMENT SRL, înregistrată 26.05.2010, sediu în Voluntari, Ilfov.
- peviitor: `/v1/scraper/jobs/?cif=26978480` → 404 (0 joburi); `/v1/firme/company/?cif=26978480` fără `scraperFile`.
- ANOFM: anunțul din fișă (nr. 3094855, 19.11.2025) a expirat la 18.11.2026; interogarea după CIF dă 0.
- 9to5.ro are un anunț activ: „Vânzator”, postat 13.11.2026, valabil până 13.12.2026 → sursă proaspătă.
- Pe 9to5.ro nu există runner central; scraperul FLOROMIN filtrează după alt angajator, deci nu dublăm.

## Reguli

- numai GET public, fără autentificare;
- numai anunțurile cu `hiringOrganization` = GRIPPEN SOFT INVESTMENT SRL;
- doar joburi publicate în ultimele 180 de zile și neexpirate;
- fără date personale (CV-uri, nume de recrutori, telefoane, e-mailuri);
- `python scraper.py` = dry run; `python scraper.py --upload` = trimitere către peviitor;
- teste: `python -m unittest discover tests -v`.
