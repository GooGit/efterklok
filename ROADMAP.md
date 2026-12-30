# Roadmap — Efterklok

Efterklok aims to stay **fast at the dinner table (<10 seconds from photo to insight)** while building a rich, searchable personal memory of meals, workouts, and 5-hour blood glucose outcomes.

## Implemented

- **Live CGM & IOB Topbar:** 60-second Nightscout polling with trend arrow, age, IOB/COB, and stale-data warning.
- **Multimodal Meal Analysis:** 1–3 photos, 1–5 dish components, Fat-Protein Units (`FPU >= 2.0` warning), printed nutrition-label reading, and optional physical scale reference (e.g., 16 cm insulin pen).
- **GPS Restaurant History (*Platsminne*):** Client-side EXIF `DateTimeOriginal` + `GPSInfo` parsing before canvas downscaling, silent geolocation fallback for fresh photos, ~150 m Haversine lookup prioritizing past meals from the same restaurant, automatic place-label inheritance, clickable restaurant filters, and `📍 Härifrån` nearby history filter.
- **Pre-Meal Chat (*Fråga Efterklok*) & Linked Pre-Bolus:** Morphological history search, temporary photo attachments, pending pre-bolus logging linked automatically to the next meal photo within 90 minutes, and chat context hand-off to New Meal.
- **Visual 5-Hour Curves & Overlay Comparison:** Inline SVG mini-curves in meal results and chat, plus 2–5 meal overlay comparison (Absolute mmol/L or Δ from `t=0`) with activity lanes and correction markers.
- **Smartwatch / Health Connect Sync:** Idempotent webhook & batch sync for hourly/daily steps, sleep hours, resting HR (with 14-day baseline), and HR-tagged workouts with multi-app deduplication.
- **Cached Pattern Insights (*Doktorsläge*):** Batch analysis of ~30 evaluated meals, time-of-day TIR buckets, workouts, corrections, and watch data.
- **Bilingual UI & AI (`EN` / `SV`):** Live `🌐 EN / SV` language switcher in the login screen and top bar plus `APP_LOCALE=en|sv` default covering the entire PWA UI, AI prompts, and synthetic demo seeder.
- **Open-Source Packaging:** Docker Compose + non-root container + scheduled nightly worker, synthetic demo seed script (`scripts/seed_demo.py`), parameterized AI safety defaults (`ENABLE_DOSE_ESTIMATES=false`), login rate-limiting, and CI tests.

## Planned

- **In-UI Meal Macro Editing:** Edit dish name, timestamp, notes, and macros directly from History cards.
- **Additional CGM Providers:** Pluggable CGM backend alongside Nightscout (LibreLinkUp polling cache, Dexcom Share, and Nightscout-compatible xDrip+/Juggluco push endpoint).
- **Pluggable AI Providers:** Provider abstraction supporting Gemini, OpenAI, Anthropic, and OpenAI-compatible local endpoints (Ollama / OpenRouter).
- **Multi-User Self-Hosting:** Optional isolated multi-tenant mode for families sharing one server.

## Intentionally Out of Scope

- **Background geofencing / push notifications:** Unreliable in PWAs and requires continuous background location tracking.
- **Barcode scanning / large food databases:** Vision models already read printed nutrition labels directly from a photo without extra friction.
- **Clinical dosing automation / closed-loop control:** Efterklok is a personal memory and reflection tool, not a medical device.
