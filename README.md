# BDeal — Multi-Vendor E-Commerce Marketplace

BDeal is a full-stack multi-vendor e-commerce marketplace integrating **Normal**, **Student**, and **Second-Hand** marketplaces on a unified catalog and inventory model, with Seller & Admin dashboards, real-time/polling messaging, second-hand offer negotiation, Wanted Board, and a grounded AI Shopping Assistant.

## Key Features

- **Unified Multi-Marketplace Catalog:** Normal (`/` & `/products/`), Student (`/student/`), and Second-Hand (`/secondhand/`) marketplaces backed by a single `Product` & `Inventory` source of truth.
- **Multi-Role RBAC (`UserRole`):** One user account can hold `customer`, `student`, `seller`, and/or `admin` roles simultaneously, enforced server-side.
- **Price History Graph & Real Discounts:** Every price change logs to `ProductPriceHistory` and renders an SVG price history chart on product pages.
- **Cart, Wishlist & Comparison:** Persistent user carts, guest-to-user cart merge on login, price-change confirmation alerts, wishlist price-drop notifications, and side-by-side product comparison.
- **Atomic Checkout & Payment Verification:** `SELECT ... FOR UPDATE` inventory locks, 15-minute `StockReservation` holds (`release_expired_reservations`), late-payment re-reserve/refund protection, unique `PaymentEvent` webhook deduplication, and multi-seller sub-order splitting (`SellerOrder`).
- **Fulfillment, Handover Code & Relisting:** Strict seller order state machine, courier tracking, hashed 6-digit one-time **Handover Code** (5-attempt limit, 72h expiry), partial cancellation refunds with commission reversal, and **"Sell it again"** relisting (`Bought on BDeal`, 1 active relisting per unit).
- **Messaging, Offers & Wanted Board:** Participant-only buyer–seller chat with JSON polling (`4s` interval), off-platform contact/payment detection & report workflow, 24h second-hand offer/counter-offer negotiation, and Wanted Board.
- **Visual Seller Dashboard & Inventory Management:** Real DB KPIs, **Seller Trust Card** (`Not enough data` below 5 tracked orders; 48h default on-time shipping window), daily/weekly/monthly trend chart, best-sellers bar chart, order-status & category donuts, and inventory health charts + low-stock alerts.
- **Admin Governance Dashboard:** Seller approval/rejection/suspension (with open-order review), student verification, product moderation, refund resolution, commission configuration, and immutable `AuditLog`.
- **AI Shopping Assistant (`/assistant/`):** Natural-language search, product comparison, **AI Budget Bundle** (`<= budget` computed server-side), Smart Deal Finder, order status (scoped to signed-in user), prompt-injection guardrails, optional Gemini API (`GEMINI_API_KEY`) with deterministic offline fallback.
- **Light & Dark Themes:** Compiled Tailwind CSS using BDeal tokens (`#FAF9F5` light / `#121412` dark).

## Technology Stack

- **Backend:** Python 3.14, Django 5.2 (`uv` package manager)
- **Database:** PostgreSQL on **NeonDB** via `DATABASE_URL` (local SQLite fallback when `DATABASE_URL` is unset)
- **Frontend:** HTML, CSS, JavaScript + **Compiled Tailwind CSS** (`tailwindcss v3.4.17` standalone CLI)
- **Security:** Argon2 password hashing, CSRF protection, Pillow image verification, rate limiting (`django.core.cache`), HMAC-verified payment callbacks.

## Setup & Local Run

1. **Install dependencies:**
   ```powershell
   uv sync
   ```
2. **Configure `.env` (copy `.env.example` -> `.env`):**
   - Set `DJANGO_SECRET_KEY`
   - Set NeonDB `DATABASE_URL=postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require`
   - Optional: set `GEMINI_API_KEY` for Gemini-backed intent parsing in `/assistant/`, and `PAYMENT_PROVIDER` (`mock`, `sslcommerz`, or `stripe`).
3. **Compile Tailwind CSS:**
   ```powershell
   .\tools\tailwindcss.exe -i .\static\src\input.css -o .\static\css\app.css --minify
   ```
4. **Apply migrations & seed non-PII dev data:**
   ```powershell
   uv run python manage.py migrate
   uv run python manage.py seed_dev_data
   ```
5. **Run the server:**
   ```powershell
   uv run python manage.py runserver
   ```

### Non-PII Development Accounts (Created by `seed_dev_data`)
- **Admin:** `admin@bdeal.test` / `DevAdmin!2026`
- **Multi-role (Customer + Verified Student + Approved Seller):** `campus.seller@bdeal.test` / `DevSeller!2026`
- **Customer:** `customer@bdeal.test` / `DevCustomer!2026`
- **Pending Seller:** `pending.seller@bdeal.test` / `DevPending!2026`

*(Never use development seed credentials in production.)*

## Maintenance & Testing

```powershell
# Run full automated test suite
uv run pytest -v

# Run linter
uv run ruff check .

# Release expired 15-minute checkout stock reservations
uv run python manage.py release_expired_reservations
```

## Known Limitations & Operational Notes

- **Live Messaging Transport:** Uses reliable 4-second JSON polling (`/messages/<id>/poll/`) rather than dedicated WebSocket workers (`Redis` + `Channels`), keeping deployment single-process friendly on standard WSGI/ASGI hosts.
- **Payment & Email Defaults:** Configured out of the box with HMAC-signed `mock` payment callbacks and Django's console email backend until live sandbox/SMTP credentials are placed in `.env`.
- **Database:** Local runs without `DATABASE_URL` in `.env` use `db.sqlite3`; set `DATABASE_URL` in `.env` to target NeonDB PostgreSQL directly.
