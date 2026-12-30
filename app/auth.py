import hmac
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.config import get_settings

COOKIE_NAME = "efterklok_session"
COOKIE_MAX_AGE_SECONDS = 365 * 24 * 60 * 60  # 1 år


def _get_serializer() -> URLSafeTimedSerializer:
    settings = get_settings()
    return URLSafeTimedSerializer(settings.app_secret_key, salt="efterklok-auth")


def verify_pin(pin: str) -> bool:
    settings = get_settings()
    return hmac.compare_digest(pin.strip(), settings.app_pin.strip())


def verify_webhook_key(key: str) -> bool:
    settings = get_settings()
    expected = settings.health_webhook_key.strip()
    if not expected or not key:
        return False
    return hmac.compare_digest(key.strip(), expected)


def create_session_token() -> str:
    return _get_serializer().dumps({"authenticated": True})


def verify_session_token(token: str) -> bool:
    try:
        data = _get_serializer().loads(token, max_age=COOKIE_MAX_AGE_SECONDS)
        return bool(data and data.get("authenticated") is True)
    except (BadSignature, SignatureExpired):
        return False


def require_auth(request: Request) -> None:
    """Validates either session cookie or Bearer/X-API-Key PIN header."""
    cookie_token = request.cookies.get(COOKIE_NAME)
    if cookie_token and verify_session_token(cookie_token):
        return

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        candidate = auth_header.removeprefix("Bearer ").strip()
        if verify_pin(candidate):
            return

    api_key = request.headers.get("X-API-Key", "")
    if api_key and verify_pin(api_key):
        return

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Ej inloggad",
    )


def require_webhook_auth(request: Request) -> None:
    """
    Autentisering för Health Connect / Pixel Watch webhook & sync:
    - Session cookie
    - Authorization: Bearer <APP_PIN eller HEALTH_WEBHOOK_KEY>
    - X-API-Key: <APP_PIN eller HEALTH_WEBHOOK_KEY>
    - Query-param ?key=<HEALTH_WEBHOOK_KEY> (accepterar ALDRIG APP_PIN i URL)
    """
    cookie_token = request.cookies.get(COOKIE_NAME)
    if cookie_token and verify_session_token(cookie_token):
        return

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        candidate = auth_header.removeprefix("Bearer ").strip()
        if verify_pin(candidate) or verify_webhook_key(candidate):
            return

    api_key = request.headers.get("X-API-Key", "")
    if api_key and (verify_pin(api_key) or verify_webhook_key(api_key)):
        return

    query_key = request.query_params.get("key", "")
    if query_key and verify_webhook_key(query_key):
        return

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Ogiltig autentisering (använd Bearer/X-API-Key eller ?key=HEALTH_WEBHOOK_KEY)",
    )


AuthDep = Annotated[None, Depends(require_auth)]
WebhookAuthDep = Annotated[None, Depends(require_webhook_auth)]
