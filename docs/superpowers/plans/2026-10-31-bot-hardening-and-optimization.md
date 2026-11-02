# Bot Hardening and Performance Optimization Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Implement all architectural, security, reliability, and performance enhancements from the independent audit report (`BOT_AUDIT_AND_COMPETITOR_ANALYSIS.md`), excluding paid rotating proxies.

**Architecture:** 
1. Security & Stealth: Remove `verify=False` SSL bypasses and elevate `BaseScraper` to support `curl_cffi` TLS browser impersonation across Trendyol, Itopya, N11, and Idefix.
2. Lifecycle & Resilience: Enforce `cancel_futures=True` on thread pool shutdown to eliminate runtime thread crash logs.
3. Verification Integrity: Extend Anti-Phantom live product detail verification to initial product discovery glitches.
4. Data Persistence & Performance: Persist `_alerted_targets` in SQLite to prevent restart spam, and replace full table scans (`len(get_all_products())`) with indexed `COUNT(*)` queries.
5. Notification Concurrency: Dispatch Telegram/Discord alerts non-blockingly so network latency never slows the scanning cycle.

**Tech Stack:** Python 3.14, SQLite3 WAL, `curl_cffi`, `requests`, `asyncio`, `pytest`.

**Spec:** `c:\Users\Abrex\Documents\fiyat_alarm_botu\BOT_AUDIT_AND_COMPETITOR_ANALYSIS.md`

## Global Constraints

- No paid rotating/residential proxy services required or purchased.
- All 477 existing pytest unit/integration tests must continue to pass 100%.
- Zero regression on Wooting installment formatting and Telegram/Discord alerts.
- Live network calls to Telegram/Discord during tests must remain strictly blocked via `tests/conftest.py`.

## Review Focus

1. SSL handshake failures on Teknosa or MediaMarkt if custom CA is missing -> Ensure standard system CAs validate properly without `verify=False`.
2. Fallback compatibility when `curl_cffi` is unavailable in certain environments -> BaseScraper must gracefully fallback to standard `requests`.
3. Concurrency race conditions when writing to `alerted_targets` table -> Use SQLite transaction with `INSERT OR IGNORE`.
4. Anti-phantom gate recursion when verifying a new product -> Ensure `is_detail_page=True` flag prevents infinite verification loops.
5. Notification queue overflow under rapid bursts -> Non-blocking dispatch via `asyncio.to_thread` or bounded task creation.

---

### Task 1: SSL Security Hardening & verify=False Removal

**Files:**
- Modify: `scrapers/teknosa.py:55-75`
- Modify: `scrapers/mediamarkt.py:70-90`
- Test: `tests/test_ssl_hardening.py`

- [x] **Step 1:** Write failing test `tests/test_ssl_hardening.py` verifying that neither TeknosaScraper nor MediaMarktScraper pass `verify=False` to HTTP sessions.
- [x] **Step 2:** Run `pytest tests/test_ssl_hardening.py` to confirm failure.
- [x] **Step 3:** Remove `verify=False` from `scrapers/teknosa.py` (lines 61, 68) and `scrapers/mediamarkt.py` (lines 75, 82).
- [x] **Step 4:** Run `pytest tests/test_ssl_hardening.py` to confirm passing.

---

### Task 2: Stealth & Anti-Bot Upgrade for Base & Remaining Scrapers

**Files:**
- Modify: `scrapers/base.py`
- Modify: `scrapers/trendyol.py`
- Modify: `scrapers/itopya.py`
- Modify: `scrapers/n11.py`
- Modify: `scrapers/idefix.py`
- Test: `tests/test_cffi_stealth_upgrade.py`

- [x] **Step 1:** Write failing test `tests/test_cffi_stealth_upgrade.py` verifying that `BaseScraper` and derived scrapers (Trendyol, Itopya, N11, Idefix) initialize and use `curl_cffi` session with Chrome impersonation when available.
- [x] **Step 2:** Run `pytest tests/test_cffi_stealth_upgrade.py` to confirm failure.
- [x] **Step 3:** Implement thread-local `cffi_session` with Chrome impersonation in `BaseScraper` in `scrapers/base.py`, with graceful fallback to `requests.Session`.
- [x] **Step 4:** Ensure Trendyol, Itopya, N11, and Idefix leverage the `curl_cffi` pipeline in `fetch_html`.
- [x] **Step 5:** Run `pytest tests/test_cffi_stealth_upgrade.py` and existing scraper tests to confirm all pass.

---

### Task 3: Clean Thread Pool Shutdown & Graceful Lifecycle

**Files:**
- Modify: `main.py`
- Test: `tests/test_graceful_shutdown.py`

- [x] **Step 1:** Write failing test `tests/test_graceful_shutdown.py` verifying that shutting down `PriceTrackerEngine` cleanly cancels pending tasks without raising `RuntimeError` or scheduling exceptions.
- [x] **Step 2:** Run `pytest tests/test_graceful_shutdown.py` to confirm failure.
- [x] **Step 3:** Update `self.executor.shutdown(wait=True, cancel_futures=True)` in `main.py` and add graceful cleanup handler.
- [x] **Step 4:** Run `pytest tests/test_graceful_shutdown.py` to confirm passing.

---

### Task 4: Anti-Phantom Gate on New Discoveries & Peer Glitches

**Files:**
- Modify: `main.py`
- Test: `tests/test_anti_phantom_new_products.py`

- [x] **Step 1:** Write failing test `tests/test_anti_phantom_new_products.py` verifying that when a newly discovered product triggers a peer price glitch from a category card (`is_detail_page=False`), it is verified against the live product detail page before sending an alert.
- [x] **Step 2:** Run `pytest tests/test_anti_phantom_new_products.py` to confirm failure.
- [x] **Step 3:** Implement anti-phantom verification check for newly discovered peer glitches in `_process_product` in `main.py`.
- [x] **Step 4:** Run `pytest tests/test_anti_phantom_new_products.py` to confirm passing.

---

### Task 5: Persistent Alerted Targets in SQLite

**Files:**
- Modify: `database.py`
- Modify: `main.py`
- Test: `tests/test_persistent_alerted_targets.py`

- [x] **Step 1:** Write failing test `tests/test_persistent_alerted_targets.py` verifying that target alerts are recorded in SQLite and loaded on startup so bot restarts do not re-alert on the same target.
- [x] **Step 2:** Run `pytest tests/test_persistent_alerted_targets.py` to confirm failure.
- [x] **Step 3:** Add `alerted_targets` table to `database.py` with methods `record_alerted_target(url, keyword, price)` and `get_alerted_targets()`.
- [x] **Step 4:** Connect `PriceTrackerEngine._load_alerted_targets()` in `main.py` to populate `_alerted_targets` from database on startup.
- [x] **Step 5:** Run `pytest tests/test_persistent_alerted_targets.py` to confirm passing.

---

### Task 6: Database Query Optimization & COUNT(*) Fix

**Files:**
- Modify: `database.py`
- Modify: `main.py`
- Test: `tests/test_db_query_optimization.py`

- [x] **Step 1:** Write failing test `tests/test_db_query_optimization.py` verifying that `get_product_count()` executes `SELECT COUNT(*)` rather than loading all products.
- [x] **Step 2:** Run `pytest tests/test_db_query_optimization.py` to confirm failure.
- [x] **Step 3:** Add `get_product_count()` in `database.py` using `SELECT COUNT(*) FROM products` with optimal indexing.
- [x] **Step 4:** Replace `len(self.db.get_all_products())` calls in `main.py` with `self.db.get_product_count()`.
- [x] **Step 5:** Run `pytest tests/test_db_query_optimization.py` to confirm passing.

---

### Task 7: Async Non-Blocking Notification Dispatch

**Files:**
- Modify: `main.py`
- Test: `tests/test_async_notification_dispatch.py`

- [x] **Step 1:** Write failing test `tests/test_async_notification_dispatch.py` verifying that sending price drop notifications does not block the async event loop thread.
- [x] **Step 2:** Run `pytest tests/test_async_notification_dispatch.py` to confirm failure.
- [x] **Step 3:** Wrap synchronous `self.notifier.send_price_drop` calls in `asyncio.to_thread` or non-blocking executor in `main.py` async loops.
- [x] **Step 4:** Run `pytest tests/test_async_notification_dispatch.py` to confirm passing.

---

### Task 8: Full Regression & Integration Verification

**Files:**
- Verify: Full pytest test suite (480+ tests)

- [x] **Step 1:** Run complete test suite `pytest` across all test modules.
- [x] **Step 2:** Verify 100% pass rate with zero regressions and zero leaked external network requests.
