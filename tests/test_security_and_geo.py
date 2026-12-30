import asyncio
import importlib.util
import io
import sys
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from PIL import Image
from sqlalchemy.orm import DeclarativeBase

# Allow running tests without live PostgreSQL / optional SDKs installed locally
if importlib.util.find_spec("asyncpg") is None and "app.database" not in sys.modules:
    fake_db_mod = types.ModuleType("app.database")

    class Base(DeclarativeBase):
        pass

    fake_db_mod.Base = Base
    fake_db_mod.engine = None
    fake_db_mod.AsyncSessionLocal = None

    async def get_db():
        yield None

    fake_db_mod.get_db = get_db
    sys.modules["app.database"] = fake_db_mod

if (
    (importlib.util.find_spec("google") is None or importlib.util.find_spec("google.genai") is None)
    and "google.genai" not in sys.modules
):
    g_mod = types.ModuleType("google")
    genai_mod = types.ModuleType("google.genai")
    genai_mod.Client = object
    gtypes_mod = types.ModuleType("google.genai.types")
    genai_mod.types = gtypes_mod
    g_mod.genai = genai_mod
    sys.modules["google"] = g_mod
    sys.modules["google.genai"] = genai_mod
    sys.modules["google.genai.types"] = gtypes_mod

from app.api.auth import (  # noqa: E402
    _LOGIN_FAILURES,
    _check_login_rate_limit,
    _clear_login_failures,
    _record_login_failure,
    extract_client_ip,
)
from app.config import Settings  # noqa: E402
from app.i18n import normalize_locale, resolve_request_locale  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
from app.schemas import ChatRequest, MealUpdateRequest  # noqa: E402
from app.services.gemini_service import (  # noqa: E402
    build_chat_system_prompt,
    build_nightly_system_prompt,
    build_vision_system_prompt,
)
from app.services.history_service import (  # noqa: E402
    DEFAULT_PLACE_RADIUS_M,
    bounding_box,
    find_nearby_meals,
    get_chat_context,
    get_history_context_for_vision,
    haversine_distance_m,
    infer_place_label,
    is_valid_coords,
)
from app.services.image_service import extract_exif_gps, get_image_full_path  # noqa: E402


class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return self

    def all(self):
        return self._rows


class FakeDB:
    def __init__(self, responses):
        self._responses = list(responses)

    async def execute(self, _stmt):
        return FakeResult(self._responses.pop(0) if self._responses else [])


class SecurityTests(unittest.TestCase):
    def setUp(self):
        _LOGIN_FAILURES.clear()

    def tearDown(self):
        _LOGIN_FAILURES.clear()

    def test_extract_client_ip_proxy_headers(self):
        req_cf = SimpleNamespace(
            headers={"cf-connecting-ip": "198.51.100.42", "x-forwarded-for": "203.0.113.9, 10.0.0.1"},
            client=SimpleNamespace(host="127.0.0.1"),
        )
        self.assertEqual(extract_client_ip(req_cf), "198.51.100.42")

        req_xff = SimpleNamespace(
            headers={"x-forwarded-for": "203.0.113.9, 10.0.0.1"},
            client=SimpleNamespace(host="127.0.0.1"),
        )
        self.assertEqual(extract_client_ip(req_xff), "203.0.113.9")

        req_direct = SimpleNamespace(
            headers={},
            client=SimpleNamespace(host="192.0.2.10"),
        )
        self.assertEqual(extract_client_ip(req_direct), "192.0.2.10")

    def test_login_rate_limiter_sliding_window(self):
        ip = "203.0.113.55"
        t0 = 1000.0
        for i in range(4):
            _record_login_failure(ip, now=t0 + i)
            self.assertIsNone(_check_login_rate_limit(ip, now=t0 + i))

        _record_login_failure(ip, now=t0 + 4)
        retry_after = _check_login_rate_limit(ip, now=t0 + 5)
        self.assertIsNotNone(retry_after)
        self.assertGreater(retry_after, 0)

        # Expires after window (default 300s)
        self.assertIsNone(_check_login_rate_limit(ip, now=t0 + 305))

        # Clears on successful login
        for i in range(5):
            _record_login_failure(ip, now=t0 + 400 + i)
        self.assertIsNotNone(_check_login_rate_limit(ip, now=t0 + 405))
        _clear_login_failures(ip)
        self.assertIsNone(_check_login_rate_limit(ip, now=t0 + 406))

    def test_insecure_default_warnings(self):
        default_cfg = Settings(
            _env_file=None,
            app_pin="1234",
            app_secret_key="dev-secret-change-in-production",
        )
        self.assertEqual(len(default_cfg.insecure_default_warnings()), 2)

        strong_cfg = Settings(
            _env_file=None,
            app_pin="849201",
            app_secret_key="a" * 48,
        )
        self.assertEqual(strong_cfg.insecure_default_warnings(), [])

    def test_image_path_traversal_guard(self):
        valid = get_image_full_path("2026/12/sample.webp")
        self.assertIsInstance(valid, Path)

        with self.assertRaises(ValueError):
            get_image_full_path("../secrets.txt")

        # Sibling directory prefix attack (e.g., data/images_evil)
        with self.assertRaises(ValueError):
            get_image_full_path("../images_evil/sample.webp")


class PromptParameterizationTests(unittest.TestCase):
    def test_locale_resolution(self):
        self.assertEqual(normalize_locale("sv-SE"), "sv")
        self.assertEqual(normalize_locale("en-GB"), "en")
        self.assertEqual(normalize_locale(None, default="sv"), "sv")

        req_hdr = SimpleNamespace(headers={"x-efterklok-locale": "sv"}, query_params={})
        self.assertEqual(resolve_request_locale(req_hdr), "sv")
        req_qry = SimpleNamespace(headers={}, query_params={"lang": "en"})
        self.assertEqual(resolve_request_locale(req_qry), "en")

    def test_safe_default_forbids_dose_estimates_both_locales(self):
        cfg = Settings(_env_file=None, app_locale="en", enable_dose_estimates=False, max_rescue_carbs_in_range_g=0)
        vision_en = build_vision_system_prompt(cfg, locale="en")
        chat_en = build_chat_system_prompt(cfg, locale="en")
        nightly_en = build_nightly_system_prompt(cfg, locale="en")
        self.assertIn("Do NOT suggest a specific number of insulin units", vision_en)
        self.assertIn("Always respond in English", vision_en)
        self.assertIn("Do NOT suggest a specific number of insulin units", chat_en)
        self.assertIn("Respond in English", nightly_en)

        vision_sv = build_vision_system_prompt(cfg, locale="sv")
        chat_sv = build_chat_system_prompt(cfg, locale="sv")
        nightly_sv = build_nightly_system_prompt(cfg, locale="sv")
        self.assertIn("Föreslå INTE ett specifikt antal insulinenheter", vision_sv)
        self.assertIn("Föreslå INTE ett specifikt antal insulinenheter", chat_sv)
        self.assertNotIn("max 15 g", nightly_sv)

    def test_opt_in_dose_estimates_and_custom_profile(self):
        cfg = Settings(
            _env_file=None,
            app_locale="sv",
            enable_dose_estimates=True,
            max_rescue_carbs_in_range_g=15,
            scale_reference_text="Red and black 16 cm insulin pen",
            custom_ai_instructions="Prefer concise bullets.",
        )
        vision_sv = build_vision_system_prompt(cfg, locale="sv")
        chat_sv = build_chat_system_prompt(cfg, locale="sv")
        nightly_sv = build_nightly_system_prompt(cfg, locale="sv")

        self.assertIn("konkret gissning på antal enheter insulin", vision_sv)
        self.assertIn("Red and black 16 cm insulin pen", vision_sv)
        self.assertIn("Prefer concise bullets.", vision_sv)
        self.assertIn("konkret gissning på antal enheter insulin", chat_sv)
        self.assertIn("max 15 g", nightly_sv)

        vision_en = build_vision_system_prompt(cfg, locale="en")
        self.assertIn("concrete insulin unit estimate", vision_en)
        self.assertIn("Red and black 16 cm insulin pen", vision_en)


class GeoAndExifTests(unittest.TestCase):
    def test_haversine_and_bounding_box(self):
        dist = haversine_distance_m(59.3293, 18.0686, 59.3303, 18.0686)
        self.assertGreaterEqual(dist, 110.0)
        self.assertLessEqual(dist, 112.5)
        self.assertEqual(haversine_distance_m(59.3293, 18.0686, 59.3293, 18.0686), 0.0)

        min_lat, max_lat, min_lon, max_lon = bounding_box(59.3293, 18.0686, 150.0)
        self.assertLess(min_lat, 59.3293)
        self.assertGreater(max_lat, 59.3293)
        self.assertLess(min_lon, 18.0686)
        self.assertGreater(max_lon, 18.0686)
        self.assertGreaterEqual(haversine_distance_m(59.3293, 18.0686, max_lat, 18.0686), 149.0)
        self.assertGreaterEqual(haversine_distance_m(59.3293, 18.0686, 59.3293, max_lon), 149.0)

    def test_coordinate_validation(self):
        self.assertTrue(is_valid_coords(59.3293, 18.0686))
        self.assertFalse(is_valid_coords(0.0, 0.0))
        self.assertFalse(is_valid_coords(91.0, 18.0))
        self.assertFalse(is_valid_coords(59.0, 181.0))
        self.assertFalse(is_valid_coords(float("nan"), 18.0))
        self.assertFalse(is_valid_coords(None, 18.0))

    def test_pillow_exif_gps_extraction(self):
        img = Image.new("RGB", (16, 16), color=(120, 180, 90))
        buf_png = io.BytesIO()
        img.save(buf_png, format="PNG")
        self.assertIsNone(extract_exif_gps(buf_png.getvalue()))

        exif_ne = img.getexif()
        gps_ne = exif_ne.get_ifd(0x8825)
        gps_ne[1] = "N"
        gps_ne[2] = (59.0, 19.0, 46.2)
        gps_ne[3] = "E"
        gps_ne[4] = (18.0, 4.0, 7.0)
        buf_ne = io.BytesIO()
        img.save(buf_ne, format="JPEG", exif=exif_ne.tobytes())
        coords_ne = extract_exif_gps(buf_ne.getvalue())
        self.assertIsNotNone(coords_ne)
        self.assertAlmostEqual(coords_ne[0], 59.3295, places=3)
        self.assertAlmostEqual(coords_ne[1], 18.0686, places=3)

        exif_sw = img.getexif()
        gps_sw = exif_sw.get_ifd(0x8825)
        gps_sw[1] = "S"
        gps_sw[2] = (34.0, 36.0, 13.3)
        gps_sw[3] = "W"
        gps_sw[4] = (58.0, 22.0, 53.8)
        buf_sw = io.BytesIO()
        img.save(buf_sw, format="JPEG", exif=exif_sw.tobytes())
        coords_sw = extract_exif_gps(buf_sw.getvalue())
        self.assertIsNotNone(coords_sw)
        self.assertAlmostEqual(coords_sw[0], -34.6037, places=3)
        self.assertAlmostEqual(coords_sw[1], -58.3816, places=3)

    def test_nearby_context_and_deduplication(self):
        now = datetime.now(timezone.utc)
        m_near = SimpleNamespace(
            id=uuid4(), eaten_at=now, dish_name="Kebabtallrik", carbs_g=75, fat_g=32, protein_g=38,
            absorption_speed="slow_fat_protein", tags=["kebab", "restaurang"], user_note=None,
            lat=59.3294, lon=18.0687, place_label="Pizzeria Demo",
            eval_status="late_rise", insulin_total_u=9.5, logged_insulin_u=9.5, logged_insulin_at=now,
            curve_data=None, bg_peak=11.4, bg_peak_min=165, bg_nadir=5.2, bg_nadir_min=45,
            ai_lesson="Steg sent pga fett.",
        )
        m_far = SimpleNamespace(
            id=uuid4(), eaten_at=now, dish_name="Sushi", carbs_g=85, fat_g=10, protein_g=25,
            absorption_speed="fast", tags=["sushi"], user_note=None,
            lat=59.3350, lon=18.0686, place_label="Annan restaurang",
            eval_status="in_range", insulin_total_u=8.0, logged_insulin_u=8.0, logged_insulin_at=now,
            curve_data=None, bg_peak=9.1, bg_peak_min=60, bg_nadir=5.0, bg_nadir_min=180,
            ai_lesson="Perfekt.",
        )

        async def _run():
            nearby = await find_nearby_meals(FakeDB([[m_near, m_far]]), 59.3293, 18.0686, radius_m=DEFAULT_PLACE_RADIUS_M)
            self.assertEqual(len(nearby), 1)
            self.assertEqual(nearby[0][0].id, m_near.id)
            self.assertEqual(infer_place_label(nearby), "Pizzeria Demo")

            hist_txt, _ = await get_history_context_for_vision(
                FakeDB([[m_near], [m_near, m_far], []]),
                now,
                lat=59.3293,
                lon=18.0686,
            )
            self.assertIn("SAMMA PLATS / RESTAURANG", hist_txt)
            self.assertIn("plats:Pizzeria Demo", hist_txt)
            self.assertEqual(hist_txt.count(str(m_near.id)), 1)

            chat_txt, _, _, direct_cnt = await get_chat_context(
                FakeDB([[m_near], [m_near], [m_far], [], []]),
                "Pizzeria Demo",
                now,
                lat=59.3293,
                lon=18.0686,
            )
            self.assertEqual(direct_cnt, 1)
            self.assertIn("Pizzeria Demo", chat_txt)

        asyncio.run(_run())

    def test_schemas_and_openapi_contract(self):
        upd = MealUpdateRequest(place_label="Pizzeria Demo")
        self.assertIn("place_label", upd.model_fields_set)
        upd_clear = MealUpdateRequest(place_label=None)
        self.assertIn("place_label", upd_clear.model_fields_set)
        upd_omit = MealUpdateRequest(dish_name="Pasta")
        self.assertNotIn("place_label", upd_omit.model_fields_set)

        chat_req = ChatRequest(message="Hej", lat=59.3293, lon=18.0686)
        self.assertEqual(chat_req.lat, 59.3293)

        schema = fastapi_app.openapi()
        get_params = {p["name"] for p in schema["paths"]["/api/meals"]["get"]["parameters"]}
        self.assertTrue({"lat", "lon", "radius_m"}.issubset(get_params))
        meal_out_props = set(schema["components"]["schemas"]["MealOut"]["properties"].keys())
        self.assertTrue({"lat", "lon", "place_label", "distance_m"}.issubset(meal_out_props))

    def test_seed_demo_curve_generator(self):
        from scripts.seed_demo import _build_cgm_curve

        pts = _build_cgm_curve(6.0, peak_delta=2.5, peak_min=70, late_delta=3.0)
        self.assertEqual(pts[0]["t"], -30)
        self.assertEqual(pts[-1]["t"], 300)
        self.assertGreater(len(pts), 60)
        self.assertTrue(all(3.1 <= p["v"] <= 16.5 for p in pts))


if __name__ == "__main__":
    unittest.main()
