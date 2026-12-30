import asyncio
import base64
import binascii
import ipaddress
import logging
import re
import socket
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.meals import to_past_ref
from app.auth import AuthDep
from app.config import get_settings
from app.database import get_db
from app.i18n import LocaleDep, tr
from app.schemas import ChatImageIn, ChatOut, ChatRequest
from app.services.gemini_service import answer_meal_chat
from app.services.history_service import (
    build_live_diabetes_context,
    enrich_meals_curves_with_corrections,
    fetch_meals_by_ids,
    get_chat_context,
)
from app.services.nightscout import NightscoutClient

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/chat", tags=["chat"])

URL_REGEX = re.compile(r"https?://[^\s<>\"']+")
MAX_CHAT_IMAGE_BYTES = 5 * 1024 * 1024


def _is_public_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
                return False
        except ValueError:
            return False
    return True


async def _fetch_chat_images(message: str) -> list[tuple[bytes, str]]:
    """Hämtar upp till 2 publika bildlänkar från chattmeddelandet så att Gemini kan se bilden."""
    urls = URL_REGEX.findall(message)[:2]
    images: list[tuple[bytes, str]] = []
    if not urls:
        return images

    async with httpx.AsyncClient(timeout=4.0, follow_redirects=False) as client:
        for url in urls:
            clean_url = url.rstrip(".,)!?;:")
            if not await asyncio.to_thread(_is_public_url, clean_url):
                continue
            try:
                resp = await client.get(clean_url, headers={"User-Agent": "Efterklok/1.0"})
                resp.raise_for_status()
                ctype = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
                if not ctype.startswith("image/"):
                    continue
                if len(resp.content) > MAX_CHAT_IMAGE_BYTES:
                    continue
                images.append((resp.content, ctype))
            except httpx.HTTPError as exc:
                logger.debug("Kunde inte hämta bildlänk i chatt (%s): %s", clean_url, exc)
    return images


def _decode_uploaded_chat_images(items: list[ChatImageIn]) -> list[tuple[bytes, str]]:
    """Avkodar temporära base64-bilder bifogade i chatten (sparas aldrig på disk eller i DB)."""
    decoded: list[tuple[bytes, str]] = []
    for item in items[:2]:
        raw_b64 = item.data_base64.strip()
        mime = (item.mime_type or "image/webp").split(";")[0].strip().lower()
        if raw_b64.startswith("data:"):
            header, _, payload = raw_b64.partition(",")
            if ";base64" in header:
                detected = header[5:].split(";")[0].strip().lower()
                if detected.startswith("image/"):
                    mime = detected
            raw_b64 = payload
        if not mime.startswith("image/"):
            continue
        try:
            raw_bytes = base64.b64decode(raw_b64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(status_code=400, detail="Ogiltig bilddata i chatten")
        if not raw_bytes or len(raw_bytes) > MAX_CHAT_IMAGE_BYTES:
            raise HTTPException(status_code=400, detail="Bilden i chatten är för stor (max 5 MB)")
        decoded.append((raw_bytes, mime))
    return decoded


@router.post("", response_model=ChatOut)
async def meal_chat(
    body: ChatRequest,
    _auth: AuthDep,
    locale: LocaleDep,
    db: AsyncSession = Depends(get_db),
) -> ChatOut:
    clean_msg = body.message.strip()
    uploaded_images = _decode_uploaded_chat_images(body.images)
    if not clean_msg and not uploaded_images:
        raise HTTPException(
            status_code=400,
            detail=tr(locale, "Skriv ett meddelande eller bifoga en bild", "Enter a message or attach a photo"),
        )

    settings = get_settings()
    if settings.enable_dose_estimates:
        default_img_msg = tr(
            locale,
            "Analysera bifogad bild (t.ex. näringsdeklaration eller mat) och ge en konkret dosgissning.",
            "Analyze the attached photo (e.g., nutrition label or meal) and give a concrete dose estimate.",
        )
    else:
        default_img_msg = tr(
            locale,
            "Analysera bifogad bild (t.ex. näringsdeklaration eller mat) och jämför med min måltidshistorik.",
            "Analyze the attached photo (e.g., nutrition label or meal) and compare with my meal history.",
        )
    effective_msg = clean_msg or default_img_msg

    now = datetime.now(timezone.utc)
    ns = NightscoutClient()

    (meals_context, activities_context, corrections_text, direct_match_count) = await get_chat_context(
        db, effective_msg, now, lat=body.lat, lon=body.lon
    )
    live_ctx, url_images = await asyncio.gather(
        build_live_diabetes_context(db, ns, now),
        _fetch_chat_images(effective_msg),
    )
    attached_images = (uploaded_images + url_images)[:3]

    history_dicts = [{"role": m.role, "text": m.text} for m in body.history]

    try:
        res = await asyncio.to_thread(
            answer_meal_chat,
            effective_msg,
            history_dicts,
            meals_context,
            activities_context,
            corrections_text,
            live_ctx["current_bg_text"],
            live_ctx["recent_insulin_text"],
            direct_match_count,
            attached_images,
            live_ctx["recent_carbs_meals_text"],
            live_ctx.get("watch_health_text"),
            locale,
        )
    except Exception as exc:
        logger.warning("Gemini-chatt misslyckades: %s", exc)
        raise HTTPException(
            status_code=503,
            detail=tr(
                locale,
                "Kunde inte kontakta AI-tjänsten just nu. Försök igen om en stund.",
                "Could not reach the AI service right now. Please try again shortly.",
            ),
        ) from exc

    ref_meals = await fetch_meals_by_ids(db, res.referenced_meal_ids)
    curve_overrides = await enrich_meals_curves_with_corrections(db, ref_meals)
    return ChatOut(
        reply=res.reply,
        referenced_meals=[to_past_ref(m, curve_overrides.get(m.id)) for m in ref_meals],
        current_bg=live_ctx["current_bg"],
        iob_u=live_ctx["iob_u"],
        cob_g=live_ctx["cob_g"],
        recent_insulin=live_ctx["recent_boluses"],
    )
