# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in Efterklok, please **do not** open a public GitHub issue. Instead, report it privately using GitHub's **Private Vulnerability Reporting** feature under the repository's **Security** tab.

Please include:
- A clear description of the issue and potential impact
- Steps to reproduce (using synthetic data only — never real health data or credentials)
- Suggested mitigation, if known

## Operational Security Guidelines

Efterklok stores sensitive personal health data (CGM curves, meal logs, activity metrics, and optional GPS coordinates):

1. **Never expose Efterklok over plain HTTP on the public internet.** Keep the app bound to `127.0.0.1` and place it behind HTTPS plus a VPN (WireGuard/Tailscale) or Cloudflare Tunnel with Cloudflare Access.
2. **Replace all default credentials** in `.env`:
   - Set a strong `APP_PIN` (never keep `1234`).
   - Generate a unique `APP_SECRET_KEY` of at least 32 random bytes (`python3 -c "import secrets; print(secrets.token_urlsafe(32))"`).
   - Set `COOKIE_SECURE=true` when serving behind HTTPS.
3. **Separate webhook keys:** If you use `?key=` authentication for Android Health Connect webhooks, always configure a dedicated random `HEALTH_WEBHOOK_KEY`. The server rejects `APP_PIN` in query strings.
4. **Never commit `.env`, database dumps, or `data/`** to version control.
5. **External AI data sharing:** Meal photos, notes, optional place labels, and compact meal/activity/CGM summaries are sent to the configured Gemini API when AI features are used. Raw GPS coordinates (`lat`/`lon`) are never sent to Gemini.
