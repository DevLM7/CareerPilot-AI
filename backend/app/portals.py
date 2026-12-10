import re
from urllib.parse import parse_qs, urlsplit

from fastapi import HTTPException

PORTALS = {
    "linkedin": ("LinkedIn Jobs", "https://www.linkedin.com/jobs/search/"),
    "indeed": ("Indeed", "https://in.indeed.com/"),
    "unstop": ("Unstop", "https://unstop.com/jobs"),
    "naukri": ("Naukri", "https://www.naukri.com/jobs-in-india"),
    "sales_navigator": ("LinkedIn Sales Navigator", "https://www.linkedin.com/sales/"),
}


def portal_for(host: str) -> str | None:
    for domain, key in (
        ("linkedin.com", "linkedin"), ("indeed.com", "indeed"), ("unstop.com", "unstop"),
        ("naukri.com", "naukri"),
    ):
        if host == domain or host.endswith(f".{domain}"):
            return key
    return None


def listing_identity(url: str, source: str) -> tuple[str, str] | None:
    """Identify pasted listing links without fetching the external page."""
    parts = urlsplit(url)
    portal = portal_for(parts.hostname or "")
    path = parts.path.rstrip("/")
    query = parse_qs(parts.query)
    if source in PORTALS and (source == "sales_navigator" or source != portal):
        raise HTTPException(422, "Choose the portal that matches the listing URL. Save Sales Navigator leads in Recruiter CRM.")
    if (source != "manual" and source not in PORTALS) or portal is None:
        return None
    match = None
    stable = ""
    if portal == "linkedin":
        match = re.fullmatch(r"/jobs/view/(?:[^/]*-)?(\d+)", path)
        if match:
            stable = f"https://www.linkedin.com/jobs/view/{match[1]}/"
    elif portal == "indeed":
        key = next(iter(query.get("jk", query.get("vjk", []))), "")
        if path in {"", "/viewjob", "/m/basecamp/viewjob", "/rc/clk", "/jobs"} and re.fullmatch(r"[a-fA-F0-9]{8,40}", key):
            stable = f"https://in.indeed.com/viewjob?jk={key.lower()}"
    elif portal == "unstop":
        match = re.fullmatch(r"/(?:jobs|internships)/[^/]*-\d+", path)
        if match:
            stable = f"https://unstop.com{path}"
    elif portal == "naukri":
        match = re.fullmatch(r"/job-listings-[^/]+", path)
        if match:
            stable = f"https://www.naukri.com{path}"
    if not stable:
        raise HTTPException(422, "Paste the link to an individual job posting. For recruiter profiles, use Recruiter CRM.")
    return portal, stable


def recruiter_source(contact: str, source: str) -> str:
    if source != PORTALS["sales_navigator"][0]:
        return source
    try:
        parts = urlsplit(contact)
        permitted = parts.scheme == "https" and not parts.username and not parts.password and portal_for(parts.hostname or "") == "linkedin"
    except ValueError:
        permitted = False
    path = parts.path.rstrip("/") if permitted else ""
    pattern = r"/sales/(?:lead|people)/[^/]+"
    if not re.fullmatch(pattern, path):
        raise HTTPException(422, f"Paste an individual {source} profile link.")
    return source

