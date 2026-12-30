from typing import Annotated, Literal

from fastapi import Depends, Request

from app.config import get_settings

Locale = Literal["en", "sv"]
SUPPORTED_LOCALES: tuple[Locale, ...] = ("en", "sv")


def normalize_locale(raw: str | None, default: str | None = None) -> Locale:
    if raw:
        val = raw.strip().lower()
        if val.startswith("sv"):
            return "sv"
        if val.startswith("en"):
            return "en"
    fallback = default if default is not None else get_settings().default_locale
    return "sv" if str(fallback).strip().lower().startswith("sv") else "en"


def resolve_request_locale(request: Request) -> Locale:
    """Resolves UI/AI locale from X-Efterklok-Locale header, ?lang= query, or APP_LOCALE."""
    header_val = request.headers.get("x-efterklok-locale")
    if header_val:
        return normalize_locale(header_val)
    query_val = request.query_params.get("lang")
    if query_val:
        return normalize_locale(query_val)
    return normalize_locale(None)


LocaleDep = Annotated[Locale, Depends(resolve_request_locale)]


TIME_BUCKETS_BY_LOCALE: dict[Locale, tuple[tuple[str, str], ...]] = {
    "sv": (
        ("breakfast", "🌅 Frukost (05–10)"),
        ("lunch", "☀️ Lunch (10–15)"),
        ("dinner", "🍽️ Middag (15–21)"),
        ("evening", "🌙 Kväll (21–05)"),
    ),
    "en": (
        ("breakfast", "🌅 Breakfast (05–10)"),
        ("lunch", "☀️ Lunch (10–15)"),
        ("dinner", "🍽️ Dinner (15–21)"),
        ("evening", "🌙 Evening (21–05)"),
    ),
}

ACTIVITY_LABELS_BY_LOCALE: dict[Locale, dict[str, str]] = {
    "sv": {
        "gym": "Gym",
        "walk": "Promenad",
        "cycling": "Cykling",
        "running": "Löpning",
        "other": "Annan träning",
    },
    "en": {
        "gym": "Gym",
        "walk": "Walk",
        "cycling": "Cycling",
        "running": "Running",
        "other": "Other workout",
    },
}


def tr(locale: Locale, sv: str, en: str) -> str:
    return sv if locale == "sv" else en
