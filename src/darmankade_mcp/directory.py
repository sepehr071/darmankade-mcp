"""Public Darmankade directory entries, without private or patient data."""

from __future__ import annotations

import json
import re
from typing import Annotated

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from .http import SITE, fetch
from .registry import tool

CITIES = "https://gw.darmankade.com/ActiveCities/GetActiveCities"
DAYS = ("saturday", "sunday", "monday", "tuesday", "wednesday", "thursday", "friday")
SLUG = r"^[A-Za-z][A-Za-z0-9-]*$"
City = Annotated[str, Field(pattern=SLUG, max_length=64, description="Case-sensitive city slug from dm_cities.")]
Specialty = Annotated[
    str, Field(pattern=SLUG, max_length=120, description="Slug from dm_specialties, e.g. dermatologist.")
]
MAX_DOCTOR_ID = 9999999999
DoctorId = Annotated[int, Field(ge=1, le=MAX_DOCTOR_ID, description="Use a doctor_id from dm_doctors.")]
Query = Annotated[str, Field(max_length=100, description="Optional Persian name or Latin slug fragment.")]
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _text(value):
    return " ".join(str(value or "").translate(_DIGITS).split())


def _match(text, query):
    def norm(s):
        return re.sub(r"[\s\u200c-]", "", _text(s).lower().replace("ي", "ی").replace("ك", "ک"))

    return norm(query) in norm(text)


async def _page(url, params=None):
    raw = await fetch(url, params)
    m = re.search(r'<script\b[^>]*\bid="__NEXT_DATA__"[^>]*>(.*?)</script>', raw, re.S)
    if not m:
        raise ToolError("The page did not include its public data. Try again later.")
    try:
        props = json.loads(m[1])["props"]["pageProps"]
    except (ValueError, TypeError, KeyError) as exc:
        raise ToolError("The page returned unexpected data.") from exc
    if not isinstance(props, dict):
        raise ToolError("The page did not return a public data object.")
    return props


async def _queries(url, params=None):
    data = await _page(url, params)
    try:
        queries = data["dehydratedState"]["queries"]
        return {q["queryKey"][0]: q["state"]["data"] for q in queries if q.get("queryKey")}
    except (AttributeError, KeyError, TypeError) as exc:
        raise ToolError("Missing Darmankade directory data.") from exc


def _index(rows, slug, query="", key="enName", name="faName"):
    if not isinstance(rows, list):
        raise ToolError(f"Missing directory entries for {slug}.")
    return [
        {"name": _text(x[name]), slug: x[key]}
        for x in rows
        if isinstance(x, dict)
        and x.get(name)
        and re.fullmatch(SLUG, x.get(key) or "")
        and (_match(x[name], query) or _match(x[key], query))
    ]


@tool("Find active Darmankade cities")
async def dm_cities(query: Query = "") -> dict:
    """Find a city name and its case-sensitive URL slug."""
    try:
        data = json.loads(await fetch(CITIES))
    except ValueError as exc:
        raise ToolError("Darmankade returned invalid city data.") from exc
    return {"cities": _index(data, "city", query, "name", "majorCity")}


@tool("Find specialties in a city")
async def dm_specialties(
    city: City = "Tehran",
    query: Query = "",
    offset: Annotated[int, Field(ge=0, le=1000)] = 0,
    limit: Annotated[int, Field(ge=1, le=100)] = 40,
) -> dict:
    """List a city's specialties or filter by Persian name or Latin slug."""
    data = await _queries(f"{SITE}/b/{city}/")
    rows = (data.get("center-province-degrees") or {}).get("informationDegree")
    items = _index(rows, "specialty", query)
    return {"city": city, "total": len(items), "offset": offset, "specialties": items[offset : offset + limit]}


@tool("Find neighborhoods by specialty")
async def dm_neighborhoods(specialty: Specialty, city: City = "Tehran") -> dict:
    """Find supported neighborhood filters for a specialty in a city."""
    data = await _queries(f"{SITE}/b/{city}/{specialty}/")
    if "plp-b" not in data:
        raise ToolError("Missing specialty directory.")
    return {"city": city, "specialty": specialty, "areas": _index(data.get("get-neigborhood-degree") or [], "area")}


def _profile(doctor_id, p):
    return {
        "doctor_id": doctor_id,
        "url": f"{SITE}/doctor/{doctor_id}/",
        "name": _text(p.get("name") or f"{p.get('firstName') or ''} {p.get('lastName') or ''}"),
        "specialty": _text(p.get("fieldName") or p.get("degreeFaName")),
        "level": _text(p.get("levelName") or p.get("degreeLevel")),
        "years_experience": p.get("experience"),
        "rating": p.get("medicativeRank", p.get("rank")),
        "comments": p.get("commentCount"),
        "first_reported_time": p.get("firstAvailableReserve") or p.get("firstTime"),
        "active": p.get("isActive"),
    }


@tool("Browse doctors by city and specialty")
async def dm_doctors(
    specialty: Specialty,
    city: City = "Tehran",
    area: Annotated[
        str | None, Field(pattern=SLUG, max_length=100, description="Optional area slug from dm_neighborhoods.")
    ] = None,
    page: Annotated[int, Field(ge=1, le=1000)] = 1,
) -> dict:
    """Browse public doctor cards in the site's order, with advertised status and first reported time."""
    zone = f"z/{area}/" if area else ""
    url = f"{SITE}/b/{city}/{zone}{specialty}/"
    data = await _queries(url, {"page": page} if page > 1 else None)
    listing = data.get("neighborhood" if area else "plp-b")
    if not isinstance(listing, dict) or not isinstance(listing.get("providers"), list):
        raise ToolError("Missing Darmankade doctor list.")
    if str(listing.get("page")) != str(page):
        raise ToolError("Darmankade did not return the requested page.")
    cards = [
        {**_profile(p["providerId"], p), "sponsored": p.get("isAd")}
        for p in listing["providers"]
        if isinstance(p, dict) and type(p.get("providerId")) is int and 1 <= p["providerId"] <= MAX_DOCTOR_ID
    ]
    return {
        "url": url + (f"?page={page}" if page > 1 else ""),
        "total": listing.get("total"),
        "page": page,
        "doctors": cards,
    }


async def _detail(doctor_id):
    data = await _queries(f"{SITE}/doctor/{doctor_id}/")
    doctor = data.get("doctor")
    if not isinstance(doctor, dict) or type(doctor.get("id")) is not int or doctor["id"] != doctor_id:
        raise ToolError("This page did not return the requested doctor.")
    return doctor, data.get("scoresByProviderId") or {}


@tool("Get a public doctor profile")
async def dm_doctor(doctor_id: DoctorId) -> dict:
    """Read a physician profile and aggregate star histogram without patient comments."""
    doctor, scores = await _detail(doctor_id)
    result = _profile(doctor_id, doctor)
    result["stars"] = {k: scores[k] for k in ("one", "two", "three", "four", "five") if k in scores}
    return result


@tool("List a doctor's practices")
async def dm_centers(doctor_id: DoctorId) -> dict:
    """Find office locations and listed weekdays. Confirm availability directly on the site."""
    doctor, _ = await _detail(doctor_id)
    return {
        "doctor_id": doctor_id,
        "centers": [
            {
                "name": _text(row.get("name")),
                "city": _text(row.get("city")),
                "address": _text(row.get("address")),
                "first_reported_time": row.get("firstAvailableReserve"),
                "weekdays": [day for day in DAYS if (row.get("timeTables") or {}).get(day) is True],
            }
            for row in (doctor.get("centers") or [])[:25]
        ],
    }
