# Contributing to Efterklok

Contributions, ideas, and bug reports are very welcome!

## Privacy Rule (Important)

**Never attach or commit real personal health data** (CGM exports, Nightscout tokens, personal meal photos, GPS coordinates, `.env` files, or database dumps) in issues, screenshots, or pull requests. Use `scripts/seed_demo.py` or synthetic fixtures for all examples and tests.

## Running Locally

```bash
cp .env.example .env
# Edit .env with local credentials
docker compose up -d --build
docker compose exec web python -m scripts.seed_demo
```

## Running Tests

All automated tests run on synthetic data without requiring a live PostgreSQL database, Nightscout instance, or Gemini API key:

```bash
python -m compileall -q app scripts
python -m unittest discover -s tests -v
node --check static/i18n.js
node --check static/app.js
node --check static/sw.js
node tests/test_exif_gps.mjs
```

## Medical Safety Guidelines

- Keep `ENABLE_DOSE_ESTIMATES=false` as the safe default in `.env.example` and `app/config.py`.
- Avoid adding hardcoded personal dosing strategies, targets, or medical claims.
- Keep the dinner-table meal logging flow fast and low-friction.
