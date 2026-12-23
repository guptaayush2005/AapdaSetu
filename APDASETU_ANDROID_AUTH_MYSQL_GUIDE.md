# APDASETU — Android APK, MySQL Auth & Google Sign-In Guide

This upgrade adds **full user authentication (MySQL + SQLAlchemy ORM + Alembic migrations + Google OAuth 2.0 + JWT/HttpOnly cookies + persistent sessions)** and a **production-ready signed Android APK (`APDASETU`)** without breaking, deleting, or redesigning any existing APDASETU feature.

---

## 1. Existing Features Preserved (Zero Breaking Changes)
- All existing disaster monitoring, XGBoost AI/ML prediction, weather APIs, river/dam maps, alerts, SOS 112, shelters, safe routes, community reports, family check-in, donations, and chatbot modules remain intact.
- Existing PostgreSQL database (`DATABASE_URL` / `psycopg`) and all legacy endpoints (including `/auth/login` demo access for `ayush` / `kausha123`) continue to work untouched.
- New authentication endpoints are cleanly isolated under **`/api/v2/auth/*`**.

---

## 2. New Files Added
### Backend (MySQL + SQLAlchemy 2.0 + Alembic)
- `backend/auth_db.py` — Separate MySQL SQLAlchemy 2.0 connection/session layer (`MYSQL_URL` / `AUTH_DATABASE_URL`).
- `backend/auth_models.py` — ORM models for all 6 required tables:
  1. `users`
  2. `user_profiles`
  3. `google_accounts`
  4. `user_sessions`
  5. `email_verification_tokens`
  6. `password_reset_tokens`
- `backend/auth_service.py` — Argon2id password hashing, HS256 JWT + refresh tokens, SHA-256 token hashing, Google ID token verification, SMTP email sender.
- `backend/auth_router.py` — FastAPI router (`/api/v2/auth/*`):
  - `POST /api/v2/auth/register`
  - `POST /api/v2/auth/verify-email` & `GET /api/v2/auth/verify-email?token=...`
  - `POST /api/v2/auth/resend-verification`
  - `POST /api/v2/auth/login`
  - `GET /api/v2/auth/google/config` (public Client ID only; never exposes secrets)
  - `POST /api/v2/auth/google`
  - `POST /api/v2/auth/refresh`
  - `GET /api/v2/auth/me`
  - `POST /api/v2/auth/logout`
  - `POST /api/v2/auth/forgot-password`
  - `POST /api/v2/auth/reset-password`
  - `GET /api/v2/auth/status`
- `alembic.ini`, `alembic/env.py`, `alembic/versions/0001_initial_auth_tables.py`
- `database/mysql_auth_schema.sql` — Direct MySQL 8.0+ InnoDB `utf8mb4` DDL script.
- `.env.example` — Complete environment variable template (no real secrets).

### Frontend (Same UI, Colors & Responsiveness)
- `frontend/app.js` — Extended login modal with **Sign In** (Email + Password + Google Sign-In + Forgot Password), **Register** (Full Name, Email, Mobile, Password, Confirm Password), **EOC / Demo** (legacy login preserved), plus automatic persistent session restore & refresh.
- `frontend/style.css` — Matching styles for the 3-tab modal, divider, and Google Sign-In button.
- `frontend/verify-email.html` — Branded email verification page.
- `frontend/reset-password.html` — Branded password reset page.

### Android Application (`android-app/`)
- `android-app/app/src/main/java/com/apdasetu/app/MainActivity.java` — Native WebView wrapper enforcing HTTPS (`usesCleartextTraffic="false"`), persistent cookies (`CookieManager`), runtime GPS permissions, file chooser, external intents (`tel:112`, SMS, email, WhatsApp, Google Maps, UPI), back-button navigation + double-tap exit, swipe-to-refresh (map-safe), live connectivity monitor, offline recovery screen with direct **Call Emergency 112**, branded splash screen, and `APDASETUAndroid/1.0` user-agent tag.
- Custom adaptive vector icon (`mipmap-anydpi-v26/ic_launcher.xml`) + legacy PNG mipmap icons (`mdpi` through `xxxhdpi`).

---

## 3. MySQL Setup & Migrations

### Option A — Import SQL Schema Directly (MySQL Workbench / CLI)
```sql
SOURCE database/mysql_auth_schema.sql;
```

### Option B — Run Alembic Migrations (Recommended)
1. Set `MYSQL_URL` in `.env` (or environment):
   ```env
   MYSQL_URL=mysql+pymysql://USER:PASSWORD@HOST:3306/apdasetu?charset=utf8mb4
   ```
   *(For managed cloud MySQL requiring TLS — e.g. Aiven, TiDB, Railway, PlanetScale — also set `MYSQL_SSL_MODE=REQUIRED` or `MYSQL_SSL_CA=/path/to/ca.pem`.)*
2. Run migrations:
   ```powershell
   .\.venv\Scripts\python.exe -m alembic upgrade head
   ```
3. To roll back if ever needed:
   ```powershell
   .\.venv\Scripts\python.exe -m alembic downgrade -1
   ```

---

## 4. Production Environment Variables (Vercel & Local `.env`)

Add these variables in **Vercel Dashboard → Project → Settings → Environment Variables** (and keep local values inside `.env`, never committed to Git):

| Variable | Purpose |
| :--- | :--- |
| `DATABASE_URL` | Existing PostgreSQL URL (disasters, shelters, donations, alerts) |
| `MYSQL_URL` | Primary MySQL URL (`mysql+pymysql://user:pass@host:3306/apdasetu?charset=utf8mb4`) |
| `MYSQL_SSL_MODE` | Set `REQUIRED` if managed MySQL requires TLS |
| `JWT_SECRET_KEY` | Strong 64-char random secret (`python -c "import secrets; print(secrets.token_hex(32))"`) |
| `JWT_ACCESS_EXPIRE_MINUTES` | Default `60` |
| `JWT_REFRESH_EXPIRE_DAYS` | Default `30` |
| `FORCE_SECURE_COOKIES` | Set `true` in production HTTPS |
| `PUBLIC_APP_URL` | `https://aapda-setu-one.vercel.app` (used in verification/reset emails) |
| `GOOGLE_CLIENT_ID` | Public Google OAuth 2.0 Web Client ID (no secret exposed in frontend) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_USE_TLS` | SMTP email settings for verification & password reset emails |

---

## 5. Google OAuth 2.0 Setup Instructions
1. Open **Google Cloud Console → APIs & Services → Credentials**.
2. Configure the **OAuth consent screen** (External → App name: **APDASETU**, support email, authorized domain `vercel.app` / your custom domain).
3. Click **Create Credentials → OAuth client ID → Web application**.
4. Add **Authorized JavaScript origins**:
   - `https://aapda-setu-one.vercel.app`
   - `http://127.0.0.1:8000`
   - `http://localhost:8000`
5. Copy the generated **Client ID** (`*.apps.googleusercontent.com`) and set it as `GOOGLE_CLIENT_ID` in `.env` and Vercel Environment Variables.
6. **Security:** Never put any Google Client Secret in `frontend/` files. The backend verifies signed Google ID tokens directly via `google-auth` (`id_token.verify_oauth2_token`).
7. **Note for Android WebView:** Google blocks raw WebView OAuth login pages. In the Android APK, tapping *Continue with Google* opens the secure Chrome Custom Tab / device browser (`AndroidBridge.openExternalUrl`) so OAuth completes safely.

---

## 6. Android APK Build Instructions
Prerequisites (already available on this laptop):
- JDK 17 (`C:\Users\sfayu\.gradle\jdks\eclipse_adoptium-17-amd64-windows.2`)
- Android SDK 35/36 (`C:\Users\sfayu\AppData\Local\Android\Sdk`)
- Gradle 9.1.0

To rebuild the signed release APK anytime:
```powershell
$env:JAVA_HOME = "C:\Users\sfayu\.gradle\jdks\eclipse_adoptium-17-amd64-windows.2"
$env:ANDROID_HOME = "C:\Users\sfayu\AppData\Local\Android\Sdk"
Set-Location android-app
& "C:\Users\sfayu\.gradle\wrapper\dists\gradle-9.1.0-bin\9agqghryom9wkf8r80qlhnts3\gradle-9.1.0\bin\gradle.bat" assembleRelease --no-daemon
```

Signed release APK output path:
```text
android-app\app\build\outputs\apk\release\app-release.apk
```
*(Signing keystore `android-app/apdasetu-release.jks` is excluded from Git via `.gitignore` — back it up safely! For Play Store / custom production signing, override `APDASETU_KEYSTORE_PASS`, `APDASETU_KEY_ALIAS`, and `APDASETU_KEY_PASS` environment variables.)*

Install on any Android phone:
1. Copy `app-release.apk` to your phone (or run `adb install android-app\app\build\outputs\apk\release\app-release.apk`).
2. Allow **Install unknown apps** when prompted.
3. Open **APDASETU**!
