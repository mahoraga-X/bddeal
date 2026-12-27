# Prompts Log

This file records the prompts and key specification inputs used during the development of **BDeal**, as required by [ecommerce_marketplace_development_plan.md](file:///d:/E_Commerce/ecommerce_marketplace_development_plan.md) and `BDeal_Antigravity_Prompt.md`.

---

## Entry 1 — Phase 0: Development Plan Analysis
- **Date:** 2026-12-21
- **Prompt / Input:** Analyze `ecommerce_marketplace_development_plan.md` and create a Phase 0 implementation plan (repository audit, architecture proposal, ERD, role-permission matrix, and phase-by-phase roadmap).

## Entry 2 — Design References & BDeal Master Build Prompt
- **Date:** 2026-12-28
- **Prompt / Input:**
  - Design references: `bdeal_home.html` and `bdeal_student_marketplace.html`.
  - Master build prompt: `BDeal_Antigravity_Prompt.md` (BDeal integrated Normal, Student, and Second-Hand marketplaces; NeonDB PostgreSQL; HTML/CSS/JS + compiled Tailwind CSS with light & dark themes; 7 approved extra features; required concurrency/order-splitting/abuse corner cases; Seller Dashboard & Inventory Management visuals).

## Entry 3 — Phase 1: Project Foundation and Database
- **Date:** 2026-12-28
- **Prompt / Input:** Approved Phase 0 plan and initiated Phase 1 (`uv` + Django 5.2 project structure, NeonDB-ready configuration, compiled Tailwind CSS pipeline, initial migrations for all multi-vendor/marketplace/extra-feature tables, non-PII `seed_dev_data` command, and automated Phase 1 schema/constraint tests).

## Entry 4 — Full Build Execution (Phases 2–16)
- **Date:** 2026-12-28
- **Prompt / Input:** User instructed `"build the whole project now"`. Implemented Phases 2–16 end to end: reusable light/dark UI components, multi-role RBAC & auth, unified catalog + price history graph + seller CRUD, cart/wishlist/compare, atomic stock-reserved checkout & HMAC-verified payment webhooks, split seller sub-orders + handover codes + second-hand relisting + verified reviews, live-polling buyer-seller chat + off-platform warnings + 24h offers + Wanted Board, Seller Dashboard & Inventory SVG charts + Seller Trust Card, Admin Governance Dashboard, grounded AI Shopping Assistant (with prompt-injection guardrails, budget bundle, and offline fallback), full automated corner-case & RBAC test suite, and complete README documentation.
