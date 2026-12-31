import html as html_module
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote_plus

import httpx
from bs4 import BeautifulSoup

from backend.app.candidate_job_events_repository import get_recommended_query, log_event
from backend.app.job_cache_repository import get_cached_searches, save_searches, search_cache_key
from backend.app.query_expansion_repository import get_cached_expansion, save_expansion

SERPAPI_BASE_URL = "https://serpapi.com/search"
BRIGHT_DATA_REQUEST_URL = "https://api.brightdata.com/request"
GROQ_BASE_URL = "https://api.groq.com/openai/v1/chat/completions"
# llama-3.1-8b-instant was retired by Groq - see llm_provider.GROQ_MODEL.
# The small model is plenty for listing a few related job titles.
GROQ_MODEL = os.environ.get("GROQ_EXPANSION_MODEL", "openai/gpt-oss-20b")
MAX_RELATED_TITLES = 3


def _strip_tag_html(raw_tag_str: str) -> str:
    # BeautifulSoup's get_text() unreliably returns empty strings against this
    # page's markup (confirmed against live responses) - stringify the tag and
    # strip markup manually instead.
    inner = re.sub(r"^<span[^>]*>|</span>$", "", raw_tag_str)
    inner = re.sub(r"<br\s*/?>", "\n", inner)
    inner = re.sub(r"<[^>]+>", " ", inner)
    return html_module.unescape(inner).strip()


# Countries SerpApi's google_jobs engine rejects as `gl` ("Unsupported `ie`
# country") but serves by `location` instead - confirmed live for Ireland, with
# listings sourced from LinkedIn, Indeed, Workday, Built In Dublin, Jooble,
# Glassdoor, Cpl, Tech Jobs In Ireland and employers' own career pages. This
# replaced scraping Indeed directly for Ireland: Indeed's terms forbid
# scrapers/bots, while SerpApi is a licensed API. (Not au/nz: Google Jobs
# returns nothing for them either way - see COUNTRY_JOB_BOARD_SCRAPERS.)
SERPAPI_LOCATION_ONLY_COUNTRIES = {"ie": "Ireland"}

# Job boards/aggregators that re-list other companies' postings. Google Jobs
# often offers several apply links for one job; the employer's own careers
# page / ATS (Workday, Greenhouse, "Careers At X"...) is preferred over these,
# then LinkedIn, then whatever came first.
_AGGREGATOR_APPLY_SITES = (
    "linkedin", "indeed", "jooble", "glassdoor", "talent.com", "bebee", "ziprecruiter",
    "jobrapido", "experteer", "simplify", "echojobs", "levels.fyi", "built in", "4dayweek",
    "fairygodboss", "hackajob", "saas jobs", "tech jobs in", "irishjobs", "jobs.ie",
    "gradireland", "monster", "totaljobs", "reed.co", "adzuna", "careerjet", "whatjobs",
    "jobleads", "lensa", "dice", "wellfound", "jobgether", "learn4good", "recruit.net",
    "trabajo", "jobsora", "jora", "seek", "naukri", "foundit", "shine", "upwork",
    "jobmesh", "jobijoba", "fyntraq", "hiring cafe", "startup jobs", "jobtome", "jobvite.com/jobs",
    "jobs.ac", "efinancialcareers", "cv-library", "jobsireland", "publicjobs", "jobfinder",
)


def _best_apply_option(apply_options: list[dict]) -> tuple[str | None, str | None]:
    """(link, site name) of the best apply link for one Google Jobs result."""
    options = [o for o in apply_options if isinstance(o, dict) and o.get("link")]
    if not options:
        return None, None

    def is_aggregator(option: dict) -> bool:
        title = (option.get("title") or "").lower()
        return any(site in title for site in _AGGREGATOR_APPLY_SITES)

    best = (
        next((o for o in options if not is_aggregator(o)), None)
        or next((o for o in options if "linkedin" in (o.get("title") or "").lower()), None)
        or options[0]
    )
    return best["link"], best.get("title")


def _search_serpapi(query: str, location: str | None, country: str, results_per_page: int) -> list[dict] | None:
    """Returns None (not []) on failure/quota-exhaustion so the caller can fall back to Bright Data."""
    api_key = os.environ.get("SERP_API_KEY")
    if not api_key:
        return None

    location_only_country = SERPAPI_LOCATION_ONLY_COUNTRIES.get(country)
    if location_only_country:
        # google_jobs rejects these as `gl` but serves them fine by location;
        # SerpApi's `location` needs its canonical names, so a free-text city
        # goes into the query instead ("software engineer Cork").
        params = {
            "engine": "google_jobs",
            "q": f"{query} {location}" if location else query,
            "location": location_only_country,
            "hl": "en",
            "api_key": api_key,
        }
    else:
        params = {"engine": "google_jobs", "q": query, "gl": country, "hl": "en", "api_key": api_key}
        if location:
            params["location"] = location

    try:
        response = httpx.get(SERPAPI_BASE_URL, params=params, timeout=30)
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, json.JSONDecodeError):
        return None

    if "error" in data:
        return None

    results = []
    for job in data.get("jobs_results", [])[:results_per_page]:
        url, apply_via = _best_apply_option(job.get("apply_options") or [])
        results.append(
            {
                "source": "serpapi",
                "id": str(job.get("job_id", "")),
                "title": job.get("title"),
                "company": job.get("company_name"),
                "location": job.get("location"),
                "description": job.get("description"),
                "url": url or job.get("share_link"),
                "apply_via": apply_via,
                "posted_at": (job.get("detected_extensions") or {}).get("posted_at"),
            }
        )
    return results


def _fetch_via_bright_data(url: str) -> str | None:
    """Fetches a URL through Bright Data's Web Unlocker product (full rendered
    HTML, proxy-routed) and returns the raw response text, or None on any
    failure (missing credentials, HTTP error). Shared by every Bright-Data-backed
    scraper below - each just parses this differently for its own target site.
    """
    api_key = os.environ.get("BRIGHT_DATA_API_KEY")
    zone = os.environ.get("BRIGHT_DATA_SERP_ZONE")
    if not api_key or not zone:
        return None

    try:
        response = httpx.post(
            BRIGHT_DATA_REQUEST_URL,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"zone": zone, "url": url, "format": "raw"},
            timeout=90,
        )
        response.raise_for_status()
        return response.text
    except httpx.HTTPError:
        return None


def _extract_balanced_json(text: str, start_marker: str) -> dict | None:
    """Finds `start_marker` in `text`, then extracts the JSON object literal that
    begins at the next `{` after it, using brace-depth counting (string-aware, so
    braces inside quoted values don't throw off the count) rather than a regex -
    sites embed page-state JSON in inline <script> blocks this way, and the blob
    is too large/nested for a regex to reliably bound.
    """
    marker_index = text.find(start_marker)
    if marker_index == -1:
        return None
    brace_start = text.find("{", marker_index)
    if brace_start == -1:
        return None

    depth = 0
    in_string = False
    escape = False
    for i in range(brace_start, len(text)):
        char = text[i]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[brace_start : i + 1])
                except json.JSONDecodeError:
                    return None
    return None


# Countries SerpApi's google_jobs engine rejects outright, and where Bright Data's
# Google-Jobs-vertical scrape below is also confirmed empty (live-tested) - routed
# straight to the locally-dominant job board for that market instead, scraped
# directly via Bright Data. Checked in _search_one_term before either of the above.
COUNTRY_JOB_BOARD_SCRAPERS = {}

# Full-description scraping costs 1 (list page) + N (detail page) Bright Data
# requests per search term, vs. 1 total for the Google-Jobs-vertical path - capped
# independently of results_per_page to bound both latency and quota burn.
LOCAL_BOARD_DETAIL_FETCH_CAP = 15




def _search_indeed(query: str, location: str | None, country: str, results_per_page: int) -> list[dict]:
    """Local job board scrape for SerpApi-unsupported countries where Indeed has
    a country-specific site (confirmed live for `ie`). Two-stage: the search
    results page embeds a JSON blob with short snippets, so each result's own
    /viewjob page is fetched too, in parallel, for the full description.
    """
    search_url = f"https://{country}.indeed.com/jobs?q={quote_plus(query)}"
    if location:
        search_url += f"&l={quote_plus(location)}"

    list_html = _fetch_via_bright_data(search_url)
    if list_html is None:
        return []

    provider_data = _extract_balanced_json(list_html, 'window.mosaic.providerData["mosaic-provider-jobcards"]')
    if not provider_data:
        return []

    cards = provider_data.get("metaData", {}).get("mosaicProviderJobCardsModel", {}).get("results", [])
    cards = [card for card in cards if card.get("jobkey")][: min(results_per_page, LOCAL_BOARD_DETAIL_FETCH_CAP)]
    if not cards:
        return []

    def fetch_one(card: dict) -> dict:
        job_key = card["jobkey"]
        job_url = f"https://{country}.indeed.com/viewjob?jk={job_key}"
        description = card.get("snippet")
        detail_html = _fetch_via_bright_data(job_url)
        if detail_html:
            try:
                detail_soup = BeautifulSoup(detail_html, "lxml")
            except Exception:
                detail_soup = None
            description_div = detail_soup.find("div", id="jobDescriptionText") if detail_soup else None
            if description_div:
                # Collapse the run of blank lines get_text() leaves behind for
                # each closed <p>/<b> tag boundary in Indeed's markup.
                description = re.sub(r"\n{3,}", "\n\n", description_div.get_text("\n")).strip()

        return {
            "source": "indeed",
            "id": job_key,
            "title": card.get("title"),
            "company": card.get("company"),
            "location": card.get("formattedLocation"),
            "description": description,
            "url": job_url,
            "posted_at": None,
        }

    with ThreadPoolExecutor(max_workers=min(len(cards), 5)) as executor:
        return list(executor.map(fetch_one, cards))


# Indeed's country sites for au/nz (same mosaic-provider-jobcards +
# jobDescriptionText structure). Kept because Google Jobs doesn't serve these
# countries at all (SerpApi: "Google hasn't returned any results", by gl or by
# location - checked live), unlike Ireland, which moved to SerpApi by location.
# Note: Indeed's terms forbid scrapers, so this path is a known terms risk.
# SEEK isn't an alternative: its robots.txt disallows `*/job/*`, which Bright
# Data's standard tier respects ("Request Failed (bad_endpoint)").
COUNTRY_JOB_BOARD_SCRAPERS["au"] = _search_indeed
COUNTRY_JOB_BOARD_SCRAPERS["nz"] = _search_indeed


def _find_react_query_data(next_data: dict, query_key_prefix: str):
    """pracuj.pl (Next.js + React Query) embeds page state as a list of
    {queryKey, state: {data}} entries under dehydratedState.queries - finds the
    first entry whose queryKey starts with the given string and returns its data.
    """
    try:
        queries = next_data["props"]["pageProps"]["dehydratedState"]["queries"]
    except (KeyError, TypeError):
        return None
    for entry in queries:
        key = entry.get("queryKey")
        if key and key[0] == query_key_prefix:
            return entry.get("state", {}).get("data")
    return None


def _search_pracuj(query: str, location: str | None, country: str, results_per_page: int) -> list[dict]:
    """Poland-only local job board scrape (SerpApi/Bright-Data-Google-Jobs both
    confirmed empty for `pl`). pracuj.pl's search-results listing only carries a
    ~250-char truncated description per job, so each result's own offer page is
    fetched too, in parallel, for the full sectioned description (technologies,
    responsibilities, requirements, offer conditions - genuinely richer than a
    flat text blob, confirmed live).
    """
    path = f"/praca/{quote_plus(query)};kw"
    if location:
        path += f"/{quote_plus(location)};wp"

    list_html = _fetch_via_bright_data(f"https://www.pracuj.pl{path}")
    if list_html is None:
        return []

    next_data = _extract_balanced_json(list_html, '__NEXT_DATA__" type="application/json">')
    if not next_data:
        return []

    job_offers_data = _find_react_query_data(next_data, "jobOffers") or {}
    offer_groups = job_offers_data.get("groupedOffers", [])
    offer_groups = [g for g in offer_groups if g.get("offers")][: min(results_per_page, LOCAL_BOARD_DETAIL_FETCH_CAP)]
    if not offer_groups:
        return []

    def fetch_one(offer_group: dict) -> dict:
        offer = offer_group["offers"][0]
        detail_url = offer["offerAbsoluteUri"]
        description = offer_group.get("jobDescription")

        detail_html = _fetch_via_bright_data(detail_url)
        if detail_html:
            detail_data = _extract_balanced_json(detail_html, '__NEXT_DATA__" type="application/json">')
            job_data = _find_react_query_data(detail_data, "jobOffer") if detail_data else None
            sections = (job_data or {}).get("textSections") or []
            full_text = "\n\n".join(section["plainText"] for section in sections if section.get("plainText"))
            if full_text:
                description = full_text

        return {
            "source": "pracuj",
            "id": str(offer_group.get("groupId", "")),
            "title": offer_group.get("jobTitle"),
            "company": offer_group.get("companyName"),
            "location": offer.get("displayWorkplace"),
            "description": description,
            "url": detail_url,
            "posted_at": offer_group.get("lastPublicated"),
        }

    with ThreadPoolExecutor(max_workers=min(len(offer_groups), 5)) as executor:
        return list(executor.map(fetch_one, offer_groups))


COUNTRY_JOB_BOARD_SCRAPERS["pl"] = _search_pracuj


def _search_bright_data(query: str, location: str | None, country: str, results_per_page: int) -> list[dict]:
    """Fallback for when SerpApi's quota is exhausted. Uses Bright Data's Web
    Unlocker product to fetch Google's Jobs vertical (udm=8) and parses the
    HTML directly - Google preloads full descriptions for every job on the
    page (confirmed live), just CSS-hidden until clicked, which a plain SERP
    API static fetch does not expose but Web Unlocker's full render does.
    More fragile than SerpApi (tied to Google's current markup) - only used
    as a fallback, not primary, for that reason.
    """
    search_text = f"{query} {location}" if location else query
    target_url = f"https://www.google.com/search?q={quote_plus(search_text)}&gl={country}&hl=en&udm=8"

    html = _fetch_via_bright_data(target_url)
    if html is None:
        return []

    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:
        return []

    results = []
    for description_span in soup.find_all("span", attrs={"jsname": "QAWWu"}):
        detail_card = next((p for p in description_span.parents if p.has_attr("data-title")), None)
        if detail_card is None:
            continue

        continuation_span = detail_card.find("span", attrs={"jsname": "ij8cu"})
        description = _strip_tag_html(str(description_span))
        if continuation_span:
            description += _strip_tag_html(str(continuation_span))
        # <br> runs in Google's markup become \n runs here - collapse to a
        # single blank line, matching the normalization the other source's
        # detail-page path already does.
        description = re.sub(r"\n{3,}", "\n\n", description).strip()

        outer_card = detail_card.parent
        meta_div = outer_card.find("div", class_="aW97bd") if outer_card else None
        company = location_text = None
        if meta_div:
            parts = [p.strip() for p in _strip_tag_html(str(meta_div)).split("·")]
            if len(parts) >= 2:
                company, location_text = parts[0], parts[1]

        apply_link = None
        if outer_card:
            link_tag = outer_card.find("a", href=True)
            apply_link = link_tag["href"] if link_tag else None

        results.append(
            {
                "source": "brightdata",
                "id": str(detail_card.get("data-encoded-docid", "")),
                "title": detail_card.get("data-title"),
                "company": company,
                "location": location_text,
                "description": description,
                "url": apply_link,
                "posted_at": None,
            }
        )
        if len(results) >= results_per_page:
            break

    return results


def _expand_query_via_groq(query: str) -> list[str]:
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        return []

    prompt = (
        f"A job seeker is searching for {query!r} roles. List up to {MAX_RELATED_TITLES} other job "
        "titles they would also be a strong fit for and should search, including titles that use "
        "different wording for a similar role (for example, for \"ML Engineer\" include \"Applied "
        "Scientist\"). Respond with only a JSON object of the form {\"titles\": [\"...\", \"...\"]}."
    )

    try:
        response = httpx.post(
            GROQ_BASE_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": GROQ_MODEL,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.3,
                "max_tokens": 200,
                "response_format": {"type": "json_object"},
            },
            timeout=15,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        titles = json.loads(content).get("titles", [])
        return [str(title) for title in titles if title][:MAX_RELATED_TITLES]
    except (httpx.HTTPError, KeyError, IndexError, TypeError, json.JSONDecodeError):
        return []


def expand_query(query: str) -> list[str]:
    normalized = query.strip().lower()
    if not normalized:
        return []

    try:
        cached = get_cached_expansion(normalized)
        if cached is not None:
            return cached
    except Exception:
        # MySQL unavailable shouldn't block search - fall through and expand uncached.
        return _expand_query_via_groq(query)

    related_titles = _expand_query_via_groq(query)
    try:
        save_expansion(normalized, related_titles)
    except Exception:
        pass
    return related_titles


def _search_one_term(
    search_term: str,
    location: str | None,
    country: str,
    results_per_page: int,
    primary_source: str = "serpapi",
) -> list[dict]:
    local_board_scraper = COUNTRY_JOB_BOARD_SCRAPERS.get(country)
    if local_board_scraper:
        # Deterministic country-based routing, not a reactive fallback - SerpApi
        # and Bright Data's Google-Jobs-vertical scrape are both confirmed empty
        # for these countries, so skip straight to the local board instead of
        # spending two calls we already know will fail.
        return local_board_scraper(search_term, location, country, results_per_page)

    if primary_source == "brightdata" and country not in SERPAPI_LOCATION_ONLY_COUNTRIES:
        # Personalized matching (job_matching_service.py) needs a bigger pool per
        # request than a one-off manual search, and Bright Data's free tier
        # (5,000/mo) has far more headroom than SerpApi's (250/mo) - primary/
        # fallback flipped for that caller only, everything else below unchanged.
        # Not for SERPAPI_LOCATION_ONLY_COUNTRIES: Bright Data's Google Jobs
        # scrape is confirmed empty there, so it would be a wasted request.
        batch = _search_bright_data(search_term, location, country, results_per_page)
        return batch if batch else (_search_serpapi(search_term, location, country, results_per_page) or [])

    batch = _search_serpapi(search_term, location, country, results_per_page)
    if batch is None:
        # SerpApi quota exhausted or unavailable - fall back to Bright Data.
        batch = _search_bright_data(search_term, location, country, results_per_page)
    return batch


def log_searched_event_safely(candidate_id: str, query_text: str) -> None:
    """Meant to be scheduled as a FastAPI BackgroundTask (see main.py's /jobs/search
    route) so it runs *after* the response is sent - log_event opens a fresh,
    unpooled connection to a remote MySQL/TiDB instance per call, which previously
    ran synchronously in the middle of every search request and added real
    latency to every /jobs/search call regardless of candidate_id's presence.
    """
    try:
        log_event(candidate_id, "searched", query_text=query_text)
    except Exception:
        pass  # history logging must never block or fail a real search


# Seniority words. Related-title expansion tends to drop them ("graduate
# software engineer" -> "Software Developer"), which pulled Senior/Principal
# roles into a graduate search (8 of 40 on a live Dublin search).
_ENTRY_LEVEL = re.compile(
    r"\b(graduate|grad|new grad|intern|internship|junior|jr|entry[- ]level|early careers?|trainee"
    r"|apprentice|apprenticeship|placement)\b",
    re.IGNORECASE,
)
_SENIOR_LEVEL = re.compile(
    r"\b(senior|sr|lead|principal|staff|head of|manager|director|architect|vp|vice president)\b",
    re.IGNORECASE,
)


def _seniority(text: str | None) -> str | None:
    """"entry", "senior", or None when the text says neither (or both)."""
    entry = bool(_ENTRY_LEVEL.search(text or ""))
    senior = bool(_SENIOR_LEVEL.search(text or ""))
    if entry == senior:
        return None
    return "entry" if entry else "senior"


def _with_query_seniority(title: str, query: str) -> str:
    """Prefix a related title with the query's seniority word if it has none of its own."""
    if _seniority(title) or not _seniority(query):
        return title
    match = (_ENTRY_LEVEL if _seniority(query) == "entry" else _SENIOR_LEVEL).search(query)
    return f"{match.group(0).title()} {title}"


def _conflicts_with_seniority(job: dict, wanted: str | None) -> bool:
    job_level = _seniority(job.get("title"))
    return wanted is not None and job_level is not None and job_level != wanted


def _dedupe_key(job: dict) -> tuple[str, str]:
    """Same job listed via different boards often differs only in company
    spelling ("Arista Networks Limited" / "Arista Networks, Inc." / "Arista")
    or a trailing "at <company>" / year in the title."""
    title = (job.get("title") or "").lower()
    title = re.split(r"\s+at\s+", title)[0]
    title = re.sub(r"\b20\d\d\b", " ", title)
    title = " ".join(re.sub(r"[^a-z0-9+#]+", " ", title).split())
    company_words = [w for w in re.sub(r"[^a-z0-9]+", " ", (job.get("company") or "").lower()).split() if w != "the"]
    return title, company_words[0] if company_words else ""


def search_jobs(
    query: str,
    location: str | None = None,
    country: str = "us",
    results_per_page: int = 10,
    candidate_id: str | None = None,
    primary_source: str = "serpapi",
) -> dict:
    used_query = query.strip()
    recommended = False

    if not used_query:
        if candidate_id:
            try:
                used_query = get_recommended_query(candidate_id) or ""
            except Exception:
                used_query = ""  # history lookup must never block a real search
        recommended = bool(used_query)
        if not used_query:
            raise ValueError(
                "Enter a keyword to search. Once you've viewed, applied to, or liked a few jobs, "
                "you'll be able to search with just your activity history."
            )

    query = used_query
    related_titles = expand_query(query)
    related_titles = [_with_query_seniority(title, query) for title in related_titles]
    all_queries = [query] + [title for title in related_titles if title.strip().lower() != query.strip().lower()]

    # Cached per term, not per whole query: related titles overlap heavily
    # between searches ("ML Engineer" and "Machine Learning Engineer" share
    # expansions), so per-term entries get reused far more. One lookup query
    # for all terms, done here rather than inside the worker threads below, so
    # parallel searches can't exhaust the small DB connection pool.
    cache_keys = {
        term: search_cache_key(term, location, country, results_per_page, primary_source) for term in all_queries
    }
    try:
        cached = get_cached_searches(list(cache_keys.values()))
    except Exception:
        cached = {}  # cache is best-effort - a DB problem just means a live search
    batches_by_term = {term: cached[key] for term, key in cache_keys.items() if key in cached}
    uncached_terms = [term for term in all_queries if term not in batches_by_term]

    # Each search term is an independent, slow (multi-second) HTTP call - run them
    # concurrently instead of sequentially, or total latency stacks up linearly
    # (confirmed live: ~15s sequential for 4 terms vs. ~5s, the slowest single call,
    # in parallel).
    if uncached_terms:
        with ThreadPoolExecutor(max_workers=len(uncached_terms)) as executor:
            fresh = dict(
                zip(
                    uncached_terms,
                    executor.map(
                        lambda term: _search_one_term(term, location, country, results_per_page, primary_source),
                        uncached_terms,
                    ),
                )
            )
        batches_by_term.update(fresh)
        try:
            # Empty batches aren't cached - see save_searches.
            save_searches({cache_keys[term]: batch for term, batch in fresh.items() if batch})
        except Exception:
            pass

    wanted_level = _seniority(query)
    seen: set[tuple[str, str]] = set()
    seen_listings: set[tuple[str, str]] = set()
    results: list[dict] = []
    for term in all_queries:  # original order, so the user's own query's results lead
        for job in batches_by_term.get(term) or []:
            key = (job["source"], job["id"])
            listing = _dedupe_key(job)
            if key in seen or (listing[0] and listing in seen_listings):
                continue
            if _conflicts_with_seniority(job, wanted_level):
                continue
            seen.add(key)
            seen_listings.add(listing)
            results.append(job)

    return {
        "count": len(results),
        "results": results,
        "expanded_titles": related_titles,
        "used_query": query,
        "recommended": recommended,
    }
