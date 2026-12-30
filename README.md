# Efterklok

**Efterklok** *(Swedish for "hindsight")* is a self-hosted meal, activity, and blood glucose memory PWA for Type 1 diabetes, integrated with **Nightscout** (xDrip+) and the **Google Gemini API**.

It is designed for **<10-second logging at the dinner table**—not as a heavy bolus calculator—and automatically reviews how every meal actually played out over the following **5-hour CGM curve** so you build a searchable, visual personal memory over time.

> [!CAUTION]
> **Medical Disclaimer — Not a Medical Device**
>
> Efterklok is a personal open-source project and is **not a medical device**. It has not been clinically tested, validated, or approved by any regulatory authority.
>
> - AI-generated carbohydrate, fat, protein, FPU, and pattern outputs can be inaccurate or wrong.
> - CGM data may be delayed, incomplete, or incorrect. Do **not** rely on Efterklok as a replacement for your CGM/sensor alarms, blood glucose meter, or healthcare team.
> - By default, `ENABLE_DOSE_ESTIMATES=false` so the AI summarizes macros and your own historical outcomes without suggesting insulin unit doses.
> - Use this software entirely at your own risk.

> [!TIP]
> **Bilingual UI & AI (`EN` / `SV`):** Switch between **English** and **Swedish** anytime using the `EN` / `SV` toggle on the login screen or top bar. Set `APP_LOCALE=en` (default) or `APP_LOCALE=sv` in `.env` for the server default and scheduled nightly evaluations.

---

## Screenshots

*All screenshots below use 100% synthetic demo data (click any image for full resolution).*

| Meal Analysis & Place Memory | 2–5 Meal Curve Overlay | Pattern Insights | Pre-Meal Chat |
| :---: | :---: | :---: | :---: |
| <img src="assets/screenshots/01-meal-analysis.png" alt="Meal analysis with macros, FPU warning, and same-restaurant GPS memory" width="210" /> | <img src="assets/screenshots/02-history-overlay.png" alt="History tab with 2-meal 5-hour CGM overlay comparison" width="210" /> | <img src="assets/screenshots/03-pattern-insights.png" alt="Cross-meal pattern insights and time-of-day TIR breakdown" width="210" /> | <img src="assets/screenshots/04-premeal-chat.png" alt="Pre-meal chat with live CGM and IOB context and linked pre-bolus" width="210" /> |
| Macros, FPU alert, components & same-restaurant 5h curve | Compare 2–5 curves side-by-side with exercise & correction markers | Diurnal TIR buckets and recurring cross-meal patterns | Query past dishes/places with live CGM/IOB & linked pre-bolus |

---

## Features

### 📸 Fast Meal Analysis, Physical Scale Reference & GPS Restaurant History
- **Live CGM & IOB in the top bar:** Polls Nightscout (`GET /api/nightscout/current`) every 60 seconds with trend arrow, reading age, active insulin (IOB), and stale-data warnings (>12 min).
- **Multi-photo capture (1–3 photos):** Take photos directly or pick from your gallery. Compressed locally to WebP before upload.
- **Insulin pen as a physical scale reference:** Place a ~16 cm insulin pen next to your plate for zero-click physical portion scaling in vision prompts (customizable via `SCALE_REFERENCE_TEXT`).
- **Macros, FPU, components & nutrition labels:** Estimates carbs, fat, protein, absorption profile (`fast`, `medium`, `slow_fat_protein`), splits dishes into 1–5 components, flags high Fat-Protein Units (`FPU >= 2.0`), and reads printed nutrition labels (`per 100 g` vs. `per serving`).
- **GPS restaurant history (*Platsminne*):** Extracts EXIF `DateTimeOriginal` and `GPSInfo` coordinates client-side *before* `<canvas>` downscaling (so even gallery photos logged after leaving a restaurant keep the restaurant's location), with a silent `navigator.geolocation` fallback for fresh photos. Automatically surfaces evaluated meals from within **~150 m**, inherits saved restaurant labels, and adds a **`📍 Härifrån`** nearby filter + clickable restaurant tags in History.
  - *Privacy:* Raw `lat`/`lon` coordinates stay strictly in your self-hosted PostgreSQL database and are **never** sent to Gemini (only optional text `place_label` and approximate distance in meters are used in context).
- **Two-way Nightscout sync:** Log boluses directly with optional pre-bolus offsets (`Now`, `-5m`, `-10m`, `-15m`) and 5-second auto-save. Sends separate timestamps for pre-bolus insulin and meal macros, with automatic duplicate-safe catch-up sync if Nightscout is temporarily unreachable.

### 💬 Pre-Meal Chat (*Fråga Efterklok*) & Linked Pre-Bolus
- Dedicated full-screen chat tab to query your past meals and restaurants before eating, attach temporary photos (e.g., nutrition labels, never saved to history), and copy a photo to *New Meal* in one click.
- Log a pending pre-bolus directly in chat—it syncs to Nightscout immediately and automatically links to the meal photo you upload within 90 minutes, carrying fresh chat context forward to the photo analysis.

### 🏃 Activities & Smartwatch / Health Connect Sync
- Quick-log workouts (`Gym`, `Walk`, `Cycling`, `Running`, `Other`) standalone or attached to a meal.
- Flexible Android Health Connect / smartwatch webhook (`POST /api/health/webhook`, e.g., via *HC Webhook* or *Tasker*) and batch sync (`POST /api/health/sync`) for hourly/daily steps, resting HR (with 14-day baseline delta), sleep hours, and HR-tagged workouts with cross-app deduplication.

### ⚡ Ad-Hoc Corrections
- Log unplanned movement (e.g., push-ups or a brisk walk), extra correction insulin, or fast rescue carbs.
- Syncs insulin/carbs to Nightscout and overlays every correction marker directly on 5-hour meal curves.

### 📊 Nightly 5-Hour Evaluation, Visual Curves & Pattern Insights
- Nightly worker (`app.jobs.nightly_eval`, also manually triggerable via 🔄) recovers failed image analyses, catch-up syncs unsynced doses/carbs/corrections, and evaluates every meal older than **5h 15m** against Nightscout CGM + treatments + overlapping meals + workouts + steps + corrections.
- Stores full 5h `curve_data` (`JSONB`), classifies each outcome (`in_range`, `high_early`, `late_rise`, `low`, `rollercoaster`, `incomplete_data`), and saves a concise `ai_lesson`.
- History includes search (dish, restaurant/place, tags), quick filters (*All*, *Deviations*, *Exercise*, *📍 Nearby*), time-of-day filters (*Breakfast*, *Lunch*, *Dinner*, *Evening*), inline SVG curves, **2–5 meal overlay comparison** (Absolute mmol/L or Δ from `t=0`, with activity lanes and correction markers), and cached cross-meal pattern analysis (*"Doktorsläge"*).

---

## How Historical Pattern Matching Works

Rather than forcing strict recipe databases or vector embeddings for everyday/restaurant food, Efterklok uses a **4-layer closed-loop pipeline**:

1. **Nightly 5h outcome distillation (`app/jobs/nightly_eval.py`):** Compresses each meal's 5-hour CGM trajectory, bolus/pre-bolus timing, workouts, steps, overlapping meals, and ad-hoc corrections into structured metrics + a 1–2 sentence `ai_lesson`, with deterministic post-checks for corrections and target range.
2. **Vision + geospatial context matching (`app/services/history_service.py`):** When you photograph a meal, the backend pulls up to 15 evaluated meals within **~150 m** (using a SQL bounding-box pre-filter + exact Haversine distance) plus the 40 most recent evaluated meals as dense one-line summaries alongside live CGM/IOB/COB, nearby activities, and watch data. Gemini matches similar dishes/kitchens in-context and returns `matched_meal_ids` so their stored 5h mini-curves render immediately.
3. **Morphological chat search (`expand_swedish_keywords`):** Pre-meal text queries expand Swedish inflections and food compounds to query `dish_name`, `place_label`, `user_note`, `tags`, and `ai_lesson` (plus nearby coordinates when available), ranking direct hits before sending context to Gemini.
4. **Cross-meal pattern summary (`POST /api/jobs/insights`):** Combines deterministic time-of-day TIR buckets with the last ~30 evaluated meals, workouts, corrections, and 14 days of watch metrics to surface 3–5 recurring patterns (diurnal sensitivity, high-FPU late rises, exercise/sleep impact).

---

## Tech Stack

- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2 (async) + `asyncpg`, PostgreSQL 16 (`JSONB`, arrays, `pg_trgm`), `google-genai`, `httpx`, `Pillow`, `itsdangerous`
- **Frontend:** Vanilla HTML/CSS/JS mobile-first PWA, Service Worker, inline SVG charts (zero frontend frameworks, zero build step, zero external CDNs)
- **Deployment:** Docker Compose, PM2, or systemd (designed to sit behind Cloudflare Tunnel, Nginx/Caddy, or a VPN)

---

## Quickstart (Docker Compose + Synthetic Demo Data)

1. **Clone and configure environment:**
   ```bash
   git clone https://github.com/GooGit/efterklok.git
   cd efterklok
   cp .env.example .env
   ```
   Edit `.env` and set at least `POSTGRES_PASSWORD`, `APP_PIN`, and a strong random `APP_SECRET_KEY` (32+ chars):
   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
   Add `GEMINI_API_KEY` for AI photo/chat analysis and `NIGHTSCOUT_URL` + `NIGHTSCOUT_TOKEN` when ready to connect your CGM.

2. **Start PostgreSQL, Web App, and Nightly Worker:**
   ```bash
   docker compose up -d --build
   ```
   The app listens on `http://127.0.0.1:8002` by default.

3. **Optional — load 100% synthetic demo data (no Nightscout or API key required):**
   ```bash
   docker compose exec web python -m scripts.seed_demo
   ```
   This populates 9 realistic demo meals with 5h CGM curves, multi-meal overlay candidates, a clustered GPS demo restaurant (*Pizzeria Demo* & *Sushi Corner Demo*), activities, corrections, 7 days of watch metrics, and cached pattern insights. Use `--reset` to wipe and re-seed.

---

## Manual Setup (Ubuntu / WSL)

```bash
# 1. Create virtualenv & install dependencies
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 2. Configure environment
cp .env.example .env
nano .env

# 3. Create PostgreSQL database and schema
sudo -u postgres createuser -P efterklok
sudo -u postgres createdb -O efterklok efterklok
psql -U efterklok -h localhost -d efterklok -f scripts/init_db.sql

# 4. Run locally
uvicorn app.main:app --host 127.0.0.1 --port 8002 --reload
```

### Upgrading an Existing Database
Idempotent SQL migrations live in `scripts/migrations/` (recent additive columns are also applied safely on startup in `app/main.py`):
```bash
for f in scripts/migrations/*.sql; do
  psql -U efterklok -h localhost -d efterklok -f "$f"
done
```

### Running in Production without Docker
- **PM2:** `pm2 start ecosystem.config.js && pm2 save` (starts `efterklok-web` on `127.0.0.1:8002` and `efterklok-nightly` at 03:30).
- **systemd:** Edit the user/paths in `systemd/efterklok.service`, `systemd/efterklok-eval.service`, and `systemd/efterklok-eval.timer`.
- **Backups:** Run `./scripts/backup.sh` to dump PostgreSQL + WebP images to `./data/backups/` (retains latest 14).

---

## Configuration (`.env`)

| Variable | Required | Default | Description |
|---|---|---|---|
| `DATABASE_URL` | Yes | — | PostgreSQL async connection URL (`postgresql+asyncpg://...`) |
| `APP_PIN` | Yes | — | PIN code for PWA login (change from placeholder!) |
| `APP_SECRET_KEY` | Yes | — | 32+ char random secret for signed session cookies |
| `COOKIE_SECURE` | Rec. | `true` | Set `true` behind HTTPS / Cloudflare Tunnel, `false` on local HTTP |
| `GEMINI_API_KEY` | For AI | `""` | Google AI Studio / Gemini API key |
| `GEMINI_MODEL` | No | `gemini-helium` | Primary Gemini model ID |
| `GEMINI_FALLBACK_MODEL` | No | `gemini-4-hydrogen` | Fallback model ID on 429/503 |
| `NIGHTSCOUT_URL` | No | `""` | Base URL of your Nightscout instance |
| `NIGHTSCOUT_TOKEN` | No | `""` | Nightscout Access Token (auto-exchanged for JWT) |
| `NIGHTSCOUT_API_SECRET` | No | `""` | Optional alternative to `NIGHTSCOUT_TOKEN` |
| `HEALTH_WEBHOOK_KEY` | No | `""` | Separate key for Health Connect `?key=` webhook auth (never reuse `APP_PIN`) |
| `APP_LOCALE` | No | `en` | Default UI & AI prompt language (`en` or `sv`; live toggle in UI) |
| `ENABLE_DOSE_ESTIMATES` | No | `false` | Opt-in flag for AI historical insulin unit estimates (`false` = neutral macro/history summary) |
| `MAX_RESCUE_CARBS_IN_RANGE_G` | No | `0` | Max rescue carbs (g) still evaluated as `in_range` (0 = any carb rescue marks `low`) |
| `SCALE_REFERENCE_TEXT` | No | `Optional ~16 cm insulin pen...` | Description of physical scale object placed next to plates |
| `CUSTOM_AI_INSTRUCTIONS` | No | `""` | Optional extra profile notes appended to AI prompts |
| `TARGET_BG_LOW` / `TARGET_BG_HIGH` | No | `4.0` / `10.0` | Target glucose range in mmol/L |
| `LOGIN_RATE_LIMIT_MAX_ATTEMPTS` | No | `5` | Max failed login attempts per IP per window |
| `LOGIN_RATE_LIMIT_WINDOW_SEC` | No | `300` | Rate-limit sliding window in seconds |
| `MAX_UPLOAD_IMAGE_MB` | No | `15` | Max size per uploaded meal image (MB) |
| `IMAGE_STORAGE_DIR` | No | `./data/images` | Local directory for compressed WebP meal images |
| `TIMEZONE` | No | `Europe/Stockholm` | IANA timezone for day buckets and scheduled evaluation |

---

## Security & Privacy

Efterklok stores sensitive personal health data (glucose curves, meals, activity, and optional GPS coordinates).

- **Never expose the app directly over plain HTTP on the public internet.** Always bind to `127.0.0.1` and place it behind HTTPS with a reverse proxy, VPN (e.g., Tailscale/WireGuard), or **Cloudflare Tunnel + Cloudflare Access**.
- Login includes per-IP sliding-window rate limiting (`CF-Connecting-IP` / `X-Forwarded-For` aware), constant-time PIN comparison, and `HttpOnly` / `SameSite=Lax` / `Secure` cookies.
- API responses set `Cache-Control: no-store` alongside `X-Content-Type-Options`, `X-Frame-Options`, and `Referrer-Policy` headers, and the Service Worker never caches `/api/` or `/images/`.
- See [SECURITY.md](SECURITY.md) for vulnerability reporting and operational guidelines.

---

## Development & Tests

```bash
# Python syntax & unit tests (uses synthetic data only)
python -m compileall -q app scripts
python -m unittest discover -s tests -v

# Frontend syntax, i18n parity & EXIF GPS parser tests
node --check static/i18n.js
node --check static/app.js
node --check static/sw.js
node tests/test_exif_gps.mjs
```

See [CONTRIBUTING.md](CONTRIBUTING.md) before opening issues or pull requests (please never attach real CGM exports or personal health data).

---

## License

Released under the [MIT License](LICENSE).
