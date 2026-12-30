import hashlib
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

MGDL_PER_MMOL = 18.0182

# Cache för Nightscout JWT-utbyte: {(base_url, access_token): (jwt, expires_monotonic)}
_JWT_CACHE: dict[tuple[str, str], tuple[str, float]] = {}

DIRECTION_ARROWS: dict[str, str] = {
    "DoubleUp": "⇈",
    "SingleUp": "↑",
    "FortyFiveUp": "↗",
    "Flat": "→",
    "FortyFiveDown": "↘",
    "SingleDown": "↓",
    "DoubleDown": "⇊",
}


class NightscoutError(Exception):
    """Raised when Nightscout cannot be reached or returns an error."""


class NightscoutClient:
    def __init__(self) -> None:
        settings = get_settings()
        self.base_url = settings.nightscout_url.rstrip("/")
        self.token = settings.nightscout_token.strip()
        self.api_secret = settings.nightscout_api_secret.strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url)

    def _headers(self, bearer_jwt: str | None = None) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.api_secret:
            headers["api-secret"] = hashlib.sha1(self.api_secret.encode("utf-8")).hexdigest()
        if bearer_jwt:
            headers["Authorization"] = f"Bearer {bearer_jwt}"
        return headers

    def _params(self, extra: dict[str, Any] | None = None, *, include_token: bool = True) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if include_token and self.token:
            params["token"] = self.token
        if extra:
            params.update(extra)
        return params

    async def _get_bearer_jwt(self, client: httpx.AsyncClient, *, force_refresh: bool = False) -> str | None:
        """Växlar in Nightscout Access Token mot en JWT via /api/v1/authorization/request/<token>."""
        if not self.token:
            return None

        cache_key = (self.base_url, self.token)
        now_mono = time.monotonic()
        if not force_refresh and cache_key in _JWT_CACHE:
            jwt_tok, exp = _JWT_CACHE[cache_key]
            if now_mono < exp:
                return jwt_tok

        auth_url = f"{self.base_url}/api/v1/authorization/request/{self.token}"
        try:
            resp = await client.get(auth_url, headers={"Accept": "application/json"})
            if resp.status_code == 200:
                payload = resp.json()
                jwt_tok = payload.get("token") if isinstance(payload, dict) else None
                if jwt_tok:
                    _JWT_CACHE[cache_key] = (str(jwt_tok), now_mono + 900)
                    return str(jwt_tok)
        except (httpx.HTTPError, ValueError) as exc:
            logger.debug("Nightscout JWT-utbyte misslyckades (faller tillbaka på ?token=): %s", exc)
        return None

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float = 10.0,
    ) -> Any:
        url = f"{self.base_url}{path}"
        async with httpx.AsyncClient(timeout=timeout) as client:
            jwt_tok = await self._get_bearer_jwt(client)
            resp = await client.request(
                method,
                url,
                json=json_body,
                headers=self._headers(jwt_tok),
                params=self._params(params, include_token=not bool(jwt_tok)),
            )
            if resp.status_code == 401 and jwt_tok:
                jwt_tok = await self._get_bearer_jwt(client, force_refresh=True)
                resp = await client.request(
                    method,
                    url,
                    json=json_body,
                    headers=self._headers(jwt_tok),
                    params=self._params(params, include_token=not bool(jwt_tok)),
                )
            resp.raise_for_status()
            return resp.json()

    async def post_bolus_treatment(
        self,
        insulin_u: float,
        given_at: datetime,
        dish_name: str,
        *,
        event_type: str = "Meal Bolus",
        carbs_g: int | None = None,
        fat_g: int | None = None,
        protein_g: int | None = None,
    ) -> str | None:
        """
        Skickar insulinbolus (och valfritt måltidens makros) till Nightscout POST /api/v1/treatments.
        Hanterar både lista ([{_id: ...}]) och enskilt objekt ({_id: ...}) i svaret.
        """
        if not self.is_configured:
            raise NightscoutError("NIGHTSCOUT_URL är inte konfigurerad")

        utc_iso = given_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        payload: dict[str, Any] = {
            "eventType": event_type,
            "insulin": round(float(insulin_u), 2),
            "created_at": utc_iso,
            "notes": f"Efterklok: {dish_name}",
            "enteredBy": "Efterklok",
        }
        if carbs_g is not None and carbs_g > 0:
            payload["carbs"] = int(carbs_g)
        if fat_g is not None and fat_g > 0:
            payload["fat"] = int(fat_g)
        if protein_g is not None and protein_g > 0:
            payload["protein"] = int(protein_g)

        try:
            data = await self._request("POST", "/api/v1/treatments", json_body=payload, timeout=10.0)
        except (httpx.HTTPError, ValueError) as exc:
            raise NightscoutError(f"Kunde inte skicka bolus till Nightscout: {exc}") from exc

        return self._extract_treatment_id(data)

    async def post_carbs_treatment(
        self,
        carbs_g: float,
        eaten_at: datetime,
        note: str | None = None,
        *,
        fat_g: int | None = None,
        protein_g: int | None = None,
    ) -> str | None:
        """Skickar kolhydrater/makros (Carb Correction) till Nightscout POST /api/v1/treatments."""
        if not self.is_configured:
            raise NightscoutError("NIGHTSCOUT_URL är inte konfigurerad")

        utc_iso = eaten_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        payload: dict[str, Any] = {
            "eventType": "Carb Correction",
            "carbs": round(float(carbs_g), 1),
            "created_at": utc_iso,
            "notes": f"Efterklok: {note}" if note else "Efterklok: Snabba kolhydrater",
            "enteredBy": "Efterklok",
        }
        if fat_g is not None and fat_g > 0:
            payload["fat"] = int(fat_g)
        if protein_g is not None and protein_g > 0:
            payload["protein"] = int(protein_g)

        try:
            data = await self._request("POST", "/api/v1/treatments", json_body=payload, timeout=10.0)
        except (httpx.HTTPError, ValueError) as exc:
            raise NightscoutError(f"Kunde inte skicka kolhydrater till Nightscout: {exc}") from exc

        return self._extract_treatment_id(data)

    @staticmethod
    def _extract_treatment_id(data: Any) -> str | None:
        if isinstance(data, list) and len(data) > 0 and isinstance(data[0], dict):
            raw_id = data[0].get("_id") or data[0].get("identifier")
            return str(raw_id) if raw_id else None
        if isinstance(data, dict):
            raw_id = data.get("_id") or data.get("identifier")
            return str(raw_id) if raw_id else None
        return None

    async def fetch_entries(self, start_dt: datetime, end_dt: datetime) -> list[dict[str, Any]]:
        """Hämtar CGM-värden från /api/v1/entries.json och konverterar till mmol/L."""
        if not self.is_configured:
            raise NightscoutError("NIGHTSCOUT_URL är inte konfigurerad")

        start_ms = int(start_dt.astimezone(timezone.utc).timestamp() * 1000)
        end_ms = int(end_dt.astimezone(timezone.utc).timestamp() * 1000)

        try:
            raw_entries = await self._request(
                "GET",
                "/api/v1/entries.json",
                params={"find[date][$gte]": start_ms, "find[date][$lte]": end_ms, "count": 500},
                timeout=15.0,
            )
        except (httpx.HTTPError, ValueError) as exc:
            raise NightscoutError(f"Fel vid hämtning av CGM-entries: {exc}") from exc

        if not isinstance(raw_entries, list):
            return []

        points: list[dict[str, Any]] = []
        for entry in raw_entries:
            sgv = entry.get("sgv")
            date_ms = entry.get("date")
            if sgv is None or date_ms is None:
                continue
            try:
                mmol = round(float(sgv) / MGDL_PER_MMOL, 1)
                ts = datetime.fromtimestamp(float(date_ms) / 1000.0, tz=timezone.utc)
                points.append({"ts": ts, "mmol": mmol})
            except (TypeError, ValueError):
                continue

        points.sort(key=lambda p: p["ts"])
        return points

    async def fetch_all_treatments(
        self,
        start_dt: datetime,
        end_dt: datetime,
        *,
        count: int = 200,
        timeout: float = 15.0,
    ) -> list[dict[str, Any]]:
        """Hämtar både insulin- och kolhydrathändelser från /api/v1/treatments.json."""
        if not self.is_configured:
            raise NightscoutError("NIGHTSCOUT_URL är inte konfigurerad")

        start_iso = start_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        end_iso = end_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.999Z")

        try:
            raw_treatments = await self._request(
                "GET",
                "/api/v1/treatments.json",
                params={"find[created_at][$gte]": start_iso, "find[created_at][$lte]": end_iso, "count": count},
                timeout=timeout,
            )
        except (httpx.HTTPError, ValueError) as exc:
            raise NightscoutError(f"Fel vid hämtning av treatments: {exc}") from exc

        if not isinstance(raw_treatments, list):
            return []

        items: list[dict[str, Any]] = []
        for tr in raw_treatments:
            created_at_str = tr.get("created_at")
            if not created_at_str:
                continue
            try:
                ts = datetime.fromisoformat(created_at_str.replace("Z", "+00:00"))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                units = float(tr.get("insulin") or 0)
                carbs = float(tr.get("carbs") or 0)
            except (TypeError, ValueError):
                continue

            if units <= 0 and carbs <= 0:
                continue

            event_type = str(tr.get("eventType") or "Bolus")
            kind = "correction" if "correction" in event_type.lower() else "bolus"
            items.append(
                {
                    "ns_id": str(tr.get("_id") or ""),
                    "ts": ts,
                    "u": round(units, 2) if units > 0 else 0.0,
                    "carbs": round(carbs, 1) if carbs > 0 else 0.0,
                    "kind": kind,
                    "notes": tr.get("notes") or "",
                }
            )

        items.sort(key=lambda d: d["ts"])
        return items

    async def fetch_treatments(
        self,
        start_dt: datetime,
        end_dt: datetime,
        *,
        count: int = 200,
        timeout: float = 15.0,
    ) -> list[dict[str, Any]]:
        """Hämtar insulindoser från /api/v1/treatments.json."""
        all_items = await self.fetch_all_treatments(start_dt, end_dt, count=count, timeout=timeout)
        return [d for d in all_items if d["u"] > 0]

    async def fetch_latest_bg(self) -> dict[str, Any] | None:
        """Hämtar senaste CGM-värdet (count=1). Returnerar None vid fel så att chatten inte blockeras."""
        if not self.is_configured:
            return None

        try:
            raw = await self._request("GET", "/api/v1/entries.json", params={"count": 1}, timeout=3.0)
        except (httpx.HTTPError, ValueError) as exc:
            logger.debug("Kunde inte hämta senaste BG från Nightscout: %s", exc)
            return None

        if not isinstance(raw, list) or not raw:
            return None

        entry = raw[0]
        sgv = entry.get("sgv")
        date_ms = entry.get("date")
        if sgv is None or date_ms is None:
            return None

        try:
            mmol = round(float(sgv) / MGDL_PER_MMOL, 1)
            ts = datetime.fromtimestamp(float(date_ms) / 1000.0, tz=timezone.utc)
        except (TypeError, ValueError):
            return None

        direction = str(entry.get("direction") or "")
        age_min = max(0, int(round((datetime.now(timezone.utc) - ts).total_seconds() / 60)))
        return {
            "mmol": mmol,
            "direction": direction,
            "arrow": DIRECTION_ARROWS.get(direction, ""),
            "age_min": age_min,
        }

    async def fetch_recent_boluses(self, hours: int = 4) -> list[dict[str, Any]]:
        """Hämtar bolusdoser från de senaste timmarna. Returnerar [] vid fel."""
        if not self.is_configured:
            return []

        now = datetime.now(timezone.utc)
        try:
            doses = await self.fetch_treatments(
                now - timedelta(hours=hours),
                now,
                count=50,
                timeout=3.0,
            )
        except NightscoutError as exc:
            logger.debug("Kunde inte hämta senaste bolusar från Nightscout: %s", exc)
            return []

        recent = [
            {
                "ns_id": d["ns_id"],
                "ts": d["ts"],
                "u": d["u"],
                "minutes_ago": max(0, int(round((now - d["ts"]).total_seconds() / 60))),
                "kind": d["kind"],
                "notes": d["notes"],
            }
            for d in doses
        ]
        recent.sort(key=lambda item: item["minutes_ago"])
        return recent

    @staticmethod
    def _extract_iob_from_status(status: dict[str, Any]) -> float | None:
        paths = [
            ("openaps", "iob", "iob"),
            ("loop", "iob", "iob"),
            ("pump", "iob", "bolusiob"),
            ("iob", "iob"),
            ("iob",),
        ]
        for path in paths:
            cur: Any = status
            for key in path:
                if isinstance(cur, dict) and key in cur:
                    cur = cur[key]
                else:
                    cur = None
                    break
            if isinstance(cur, (int, float)) and not isinstance(cur, bool):
                return round(float(cur), 2)
        return None

    async def fetch_latest_iob(self) -> dict[str, Any] | None:
        """Hämtar aktivt insulin (IOB) från /api/v1/devicestatus.json. Returnerar None vid fel."""
        if not self.is_configured:
            return None

        try:
            raw = await self._request("GET", "/api/v1/devicestatus.json", params={"count": 1}, timeout=3.0)
        except (httpx.HTTPError, ValueError) as exc:
            logger.debug("Kunde inte hämta IOB från Nightscout: %s", exc)
            return None

        if not isinstance(raw, list) or not raw or not isinstance(raw[0], dict):
            return None

        status = raw[0]
        iob_val = self._extract_iob_from_status(status)
        if iob_val is None:
            return None

        age_min = 0
        now = datetime.now(timezone.utc)
        created_at_str = status.get("created_at")
        mills = status.get("mills")
        try:
            if created_at_str:
                ts = datetime.fromisoformat(str(created_at_str).replace("Z", "+00:00"))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                age_min = max(0, int(round((now - ts).total_seconds() / 60)))
            elif mills is not None:
                ts = datetime.fromtimestamp(float(mills) / 1000.0, tz=timezone.utc)
                age_min = max(0, int(round((now - ts).total_seconds() / 60)))
        except (TypeError, ValueError):
            pass

        if age_min > 30:
            return None

        return {"iob_u": iob_val, "age_min": age_min}


def find_matching_insulin(
    treatments: list[dict[str, Any]],
    target_dt: datetime,
    target_u: float,
    window_min: int = 10,
) -> dict[str, Any] | None:
    """Returnerar befintlig Nightscout-post om samma insulindos redan finns nära target_dt."""
    for tr in treatments:
        if tr.get("u", 0) <= 0:
            continue
        diff_sec = abs((tr["ts"] - target_dt).total_seconds())
        if diff_sec <= window_min * 60 and abs(tr["u"] - target_u) < 0.05:
            return tr
    return None


def has_matching_carbs(
    treatments: list[dict[str, Any]],
    target_dt: datetime,
    window_min: int = 15,
) -> bool:
    """Returnerar True om Nightscout redan har registrerade kolhydrater nära target_dt."""
    for tr in treatments:
        if tr.get("carbs", 0) <= 0:
            continue
        if abs((tr["ts"] - target_dt).total_seconds()) <= window_min * 60:
            return True
    return False


async def sync_meal_to_nightscout(
    ns: NightscoutClient,
    meal: Any,
    insulin_u: float,
    given_at: datetime,
    *,
    check_existing: bool = False,
) -> tuple[str | None, bool]:
    """
    Synkar en måltids insulin (vid given_at) och makros (vid meal.eaten_at) till Nightscout.
    Vid pre-bolus/tidsavstånd >= 60 sek skickas insulinet vid given_at och maten vid eaten_at.
    När check_existing=True kontrolleras Nightscout först för att garantera inga dubbletter.
    Returnerar (ns_treatment_id, carbs_synced).
    """
    has_macros = meal.carbs_g > 0
    fat_g = meal.fat_g if meal.fat_g > 0 else None
    protein_g = meal.protein_g if meal.protein_g > 0 else None
    time_diff_sec = abs((given_at - meal.eaten_at).total_seconds())

    existing: list[dict[str, Any]] = []
    if check_existing:
        min_dt = min(given_at, meal.eaten_at) - timedelta(minutes=20)
        max_dt = max(given_at, meal.eaten_at) + timedelta(minutes=20)
        existing = await ns.fetch_all_treatments(min_dt, max_dt, count=50, timeout=10.0)

    matched_ins = find_matching_insulin(existing, given_at, insulin_u) if check_existing else None
    carbs_already_in_ns = (
        has_matching_carbs(existing, meal.eaten_at) or has_matching_carbs(existing, given_at)
    ) if check_existing else False

    if matched_ins is not None:
        ns_id = matched_ins.get("ns_id") or "existing-in-ns"
        if has_macros and not carbs_already_in_ns:
            try:
                await ns.post_carbs_treatment(
                    carbs_g=meal.carbs_g,
                    eaten_at=meal.eaten_at,
                    note=meal.dish_name,
                    fat_g=fat_g,
                    protein_g=protein_g,
                )
                return ns_id, True
            except NightscoutError as exc:
                logger.warning("Kunde inte komplettera måltidens makros i Nightscout: %s", exc)
                return ns_id, False
        return ns_id, bool(carbs_already_in_ns)

    if has_macros and time_diff_sec >= 60:
        ns_id = await ns.post_bolus_treatment(
            insulin_u=insulin_u,
            given_at=given_at,
            dish_name=meal.dish_name,
        )
        if carbs_already_in_ns:
            return ns_id, True
        try:
            await ns.post_carbs_treatment(
                carbs_g=meal.carbs_g,
                eaten_at=meal.eaten_at,
                note=meal.dish_name,
                fat_g=fat_g,
                protein_g=protein_g,
            )
            return ns_id, True
        except NightscoutError as exc:
            logger.warning("Kunde inte skicka måltidens makros separat till Nightscout: %s", exc)
            return ns_id, False

    send_macros = has_macros and not carbs_already_in_ns
    ns_id = await ns.post_bolus_treatment(
        insulin_u=insulin_u,
        given_at=given_at,
        dish_name=meal.dish_name,
        carbs_g=meal.carbs_g if send_macros else None,
        fat_g=fat_g if send_macros else None,
        protein_g=protein_g if send_macros else None,
    )
    return ns_id, bool(has_macros)
