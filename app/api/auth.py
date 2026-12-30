from collections import deque
import math
import time

from fastapi import APIRouter, HTTPException, Request, Response, status

from app.auth import (
    COOKIE_MAX_AGE_SECONDS,
    COOKIE_NAME,
    create_session_token,
    verify_pin,
    verify_session_token,
)
from app.config import get_settings
from app.i18n import LocaleDep, tr
from app.schemas import LoginRequest

router = APIRouter(prefix="/api/auth", tags=["auth"])

# In-memory sliding-window tracker: {client_ip: deque[monotonic_ts]}
_LOGIN_FAILURES: dict[str, deque[float]] = {}
_MAX_TRACKED_IPS = 1000


def extract_client_ip(request: Request) -> str:
    """Resolves client IP behind Cloudflare Tunnel / reverse proxies."""
    cf_ip = (request.headers.get("cf-connecting-ip") or "").strip()
    if cf_ip:
        return cf_ip[:64]

    xff = (request.headers.get("x-forwarded-for") or "").strip()
    if xff:
        first_ip = xff.split(",")[0].strip()
        if first_ip:
            return first_ip[:64]

    if request.client and request.client.host:
        return str(request.client.host)[:64]
    return "unknown"


def _prune_old_failures(now: float, window_sec: int) -> None:
    cutoff = now - window_sec
    stale_keys = []
    for ip, stamps in _LOGIN_FAILURES.items():
        while stamps and stamps[0] <= cutoff:
            stamps.popleft()
        if not stamps:
            stale_keys.append(ip)
    for ip in stale_keys:
        _LOGIN_FAILURES.pop(ip, None)


def _check_login_rate_limit(client_ip: str, *, now: float | None = None) -> int | None:
    """Returns Retry-After seconds if rate-limited, otherwise None."""
    settings = get_settings()
    max_attempts = max(1, settings.login_rate_limit_max_attempts)
    window_sec = max(10, settings.login_rate_limit_window_sec)
    ts = time.monotonic() if now is None else now
    cutoff = ts - window_sec

    stamps = _LOGIN_FAILURES.get(client_ip)
    if not stamps:
        return None
    while stamps and stamps[0] <= cutoff:
        stamps.popleft()
    if not stamps:
        _LOGIN_FAILURES.pop(client_ip, None)
        return None
    if len(stamps) >= max_attempts:
        retry_after = max(1, int(math.ceil(stamps[0] + window_sec - ts)))
        return retry_after
    return None


def _record_login_failure(client_ip: str, *, now: float | None = None) -> None:
    settings = get_settings()
    window_sec = max(10, settings.login_rate_limit_window_sec)
    ts = time.monotonic() if now is None else now
    if len(_LOGIN_FAILURES) >= _MAX_TRACKED_IPS and client_ip not in _LOGIN_FAILURES:
        _prune_old_failures(ts, window_sec)
        if len(_LOGIN_FAILURES) >= _MAX_TRACKED_IPS:
            oldest_key = next(iter(_LOGIN_FAILURES))
            _LOGIN_FAILURES.pop(oldest_key, None)
    stamps = _LOGIN_FAILURES.setdefault(client_ip, deque())
    stamps.append(ts)


def _clear_login_failures(client_ip: str) -> None:
    _LOGIN_FAILURES.pop(client_ip, None)


@router.post("/login")
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    locale: LocaleDep,
) -> dict[str, bool]:
    client_ip = extract_client_ip(request)
    retry_after = _check_login_rate_limit(client_ip)
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=tr(
                locale,
                f"För många misslyckade inloggningsförsök. Vänta {retry_after} sekunder.",
                f"Too many failed login attempts. Please wait {retry_after} seconds.",
            ),
            headers={"Retry-After": str(retry_after)},
        )

    if not verify_pin(body.pin):
        _record_login_failure(client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=tr(locale, "Fel PIN-kod", "Incorrect PIN"),
        )

    _clear_login_failures(client_ip)
    settings = get_settings()
    is_https = (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").lower() == "https"
    )
    token = create_session_token()
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=COOKIE_MAX_AGE_SECONDS,
        httponly=True,
        secure=settings.cookie_secure and is_https,
        samesite="lax",
        path="/",
    )
    return {"authenticated": True}


@router.post("/logout")
async def logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(key=COOKIE_NAME, path="/")
    return {"authenticated": False}


@router.get("/me")
async def me(request: Request) -> dict[str, bool | str]:
    token = request.cookies.get(COOKIE_NAME)
    settings = get_settings()
    return {
        "authenticated": bool(token and verify_session_token(token)),
        "locale": settings.default_locale,
    }
