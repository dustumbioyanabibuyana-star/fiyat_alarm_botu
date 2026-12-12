"""
FastAPI Local Web Dashboard for Fiyat Alarm Botu.
Provides local browser monitoring, product search, live charts, and target management on 127.0.0.1:8080.
Runs non-blockingly as a background daemon thread.
"""

import ipaddress
import logging
import os
from pathlib import Path
import secrets
import threading
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
import uvicorn

try:
    from .database import Database
    from .chart_generator import generate_price_chart
    from .scrapers.base import DomainCircuitBreaker
except (ImportError, ValueError):
    from database import Database
    from chart_generator import generate_price_chart
    from scrapers.base import DomainCircuitBreaker

logger = logging.getLogger("fiyat_alarm_botu.web_dashboard")

_TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


class BulkAddRequest(BaseModel):
    urls: List[str]
    category: Optional[str] = "Toplu Ekleme"
    target_price: Optional[float] = None


class GamingModeRequest(BaseModel):
    duration_minutes: int = 60


class AddTargetRequest(BaseModel):
    url: str
    target_price: Optional[float] = None
    category: Optional[str] = ""


def create_app(db: Database, engine: Optional[Any] = None, auth_token: Optional[str] = None) -> FastAPI:
    """Factory creating configured FastAPI dashboard application with security hardening."""
    app = FastAPI(
        title="Fiyat Alarm Botu Dashboard",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))
    expected_token = (auth_token if auth_token is not None else os.environ.get("DASHBOARD_AUTH_TOKEN", "")).strip()
    local_origins = {"127.0.0.1", "localhost", "::1", "testserver"}

    @app.middleware("http")
    async def security_guard_middleware(request: Request, call_next):
        origin = request.headers.get("origin") or request.headers.get("referer")
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and origin:
            try:
                orig_host = (urlparse(origin).hostname or "").lower()
            except Exception:
                orig_host = ""
            req_host = (request.url.hostname or "").lower()
            if orig_host and orig_host not in local_origins and orig_host != req_host:
                return JSONResponse(status_code=403, content={"detail": "Cross-origin istek reddedildi."})

        if expected_token and (request.url.path.startswith("/api/") or request.method in ("POST", "PUT", "PATCH", "DELETE")):
            auth_hdr = request.headers.get("authorization", "")
            bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
            api_key = request.headers.get("x-api-key", "").strip()
            provided = bearer or api_key
            if not provided or not secrets.compare_digest(provided, expected_token):
                return JSONResponse(status_code=401, content={"detail": "Yetkisiz erişim."})

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def _fetch_store_health_payload() -> Dict[str, Any]:
        cb = DomainCircuitBreaker()
        known = []
        if engine and hasattr(engine, "categories"):
            for c in getattr(engine, "categories", []):
                u = c.get("url") if isinstance(c, dict) else str(c)
                if u:
                    known.append(cb.canonical_domain(u))
        if engine and hasattr(engine, "products"):
            for p in getattr(engine, "products", []):
                u = p.get("url") if isinstance(p, dict) else str(p)
                if u:
                    known.append(cb.canonical_domain(u))

        data = cb.get_all_metrics(known_domains=known)
        adaptive_metrics = engine.get_adaptive_metrics() if (engine and hasattr(engine, "get_adaptive_metrics")) else {}
        for s in data["stores"]:
            d = s["domain"]
            if engine and hasattr(engine, "get_store_label"):
                s["store_name"] = engine.get_store_label(d)
            else:
                s["store_name"] = d.capitalize()

            # Separate Circuit Breaker and Adaptive Scheduler views
            s["circuit_breaker"] = {
                "state": s.get("circuit_state", "CLOSED"),
                "is_probing": s.get("is_probing", False),
                "cooldown_remaining_sec": s.get("cooldown_remaining_sec", 0),
                "reason": s.get("circuit_open_reason"),
                "last_429_at": s.get("last_429_at"),
                "consecutive_429": s.get("consecutive_429", 0),
                "active_retry_after_sec": s.get("active_retry_after_sec", 0),
            }
            s["adaptive_scheduler"] = adaptive_metrics.get(d, {
                "domain": d,
                "schedule_mode": "NORMAL",
                "base_interval_sec": 180,
                "current_interval_sec": 180,
                "next_eligible_scan_in_sec": 0,
                "mode_change_reason": "Standart mod (NORMAL: 180s)",
                "warmup_clean_cycles": 0,
                "warmup_required_cycles": 0,
                "ewma_latency_ms": s.get("p50_latency_ms", 0.0),
                "http_error_rate_pct": round(100.0 - float(s.get("success_rate_pct", 100.0)), 1) if s.get("total_requests", 0) > 0 else 0.0,
                "last_scanned_at": None,
                "last_successful_scan_at": s.get("last_success_at"),
                "last_429_at": s.get("last_429_at"),
            })
        return data

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        all_products = db.get_all_products()
        stores = sorted(list({p["store"] for p in all_products if p.get("store")}))
        top_discounts = db.get_top_discounts(limit=10, hours=24)
        stats = {
            "total_products": len(all_products),
            "stores_count": len(stores),
            "top_discounts": top_discounts,
        }
        gm_active = bool(engine.is_gaming_mode_active()) if (engine and hasattr(engine, "is_gaming_mode_active")) else False
        gm_rem = ((engine.get_gaming_mode_remaining_seconds() + 59) // 60) if (gm_active and engine) else 0
        gaming_mode_info = {
            "active": gm_active,
            "remaining_minutes": gm_rem,
        }
        store_health = _fetch_store_health_payload()
        return templates.TemplateResponse(
            request=request,
            name="dashboard.html",
            context={
                "stats": stats,
                "stores": stores,
                "products": all_products[:150],
                "gaming_mode": gaming_mode_info,
                "store_health": store_health,
            },
        )

    @app.get("/api/store-health")
    async def get_store_health():
        return _fetch_store_health_payload()

    @app.get("/api/stats")
    async def get_stats():
        all_products = db.get_all_products()
        stores = sorted(list({p["store"] for p in all_products if p.get("store")}))
        top_discounts = db.get_top_discounts(limit=10, hours=24)
        payload = {
            "total_products": len(all_products),
            "stores_count": len(stores),
            "top_discounts": top_discounts,
        }
        if engine and hasattr(engine, "get_vip_metrics"):
            payload["vip_fastlane"] = engine.get_vip_metrics()
        if engine and hasattr(engine, "get_cache_metrics"):
            payload["product_cache"] = engine.get_cache_metrics()
        if engine and hasattr(engine, "get_concurrency_metrics"):
            payload["concurrency"] = engine.get_concurrency_metrics()
        if engine and hasattr(engine, "get_adaptive_metrics"):
            payload["adaptive_scheduling"] = engine.get_adaptive_metrics()
        return payload

    @app.get("/api/vip-fastlane")
    async def get_vip_fastlane():
        if engine and hasattr(engine, "get_vip_metrics"):
            return engine.get_vip_metrics()
        return {"is_running": False}

    @app.get("/api/cache-status")
    async def get_cache_status():
        if engine and hasattr(engine, "get_cache_metrics"):
            return {"status": "ok", "product_cache": engine.get_cache_metrics()}
        return {"status": "ok", "product_cache": {}}

    @app.get("/api/concurrency")
    async def get_concurrency():
        if engine and hasattr(engine, "get_concurrency_metrics"):
            return {"status": "ok", "concurrency": engine.get_concurrency_metrics()}
        return {"status": "ok", "concurrency": {"global": {}, "stores": {}}}

    @app.get("/api/adaptive-schedule")
    async def get_adaptive_schedule():
        if engine and hasattr(engine, "get_adaptive_metrics"):
            return {"status": "ok", "adaptive_scheduling": engine.get_adaptive_metrics()}
        return {"status": "ok", "adaptive_scheduling": {}}

    @app.get("/api/products")
    async def get_products(
        search: Optional[str] = Query(None),
        store: Optional[str] = Query(None),
        limit: int = Query(100, ge=1, le=500),
    ):
        products = db.get_all_products()
        filtered = []
        for p in products:
            if store and p.get("store") != store:
                continue
            if search and search.lower() not in (p.get("title") or "").lower():
                continue
            filtered.append(p)
            if len(filtered) >= limit:
                break
        return filtered

    @app.get("/api/chart/{product_id}")
    async def get_chart(product_id: int):
        product = db.get_product_by_id(product_id)
        if not product:
            raise HTTPException(status_code=404, detail="Ürün bulunamadı")

        history = db.get_product_history(product_id)
        chart_bytes = generate_price_chart(product, history)
        return Response(content=chart_bytes, media_type="image/png")

    @app.get("/api/gaming-mode")
    async def get_gaming_mode():
        if not engine or not hasattr(engine, "is_gaming_mode_active"):
            return {"active": False, "remaining_seconds": 0, "remaining_minutes": 0}
        active = engine.is_gaming_mode_active()
        rem_sec = engine.get_gaming_mode_remaining_seconds()
        return {
            "active": active,
            "remaining_seconds": rem_sec,
            "remaining_minutes": (rem_sec + 59) // 60 if active else 0,
        }

    @app.post("/api/gaming-mode")
    async def enable_gaming_mode(req: GamingModeRequest):
        if not engine or not hasattr(engine, "set_gaming_mode"):
            raise HTTPException(status_code=503, detail="Bot motoru bagli degil")
        engine.set_gaming_mode(req.duration_minutes)
        rem_sec = engine.get_gaming_mode_remaining_seconds()
        return {
            "success": True,
            "active": True,
            "duration_minutes": req.duration_minutes,
            "remaining_minutes": (rem_sec + 59) // 60,
        }

    @app.delete("/api/gaming-mode")
    async def disable_gaming_mode():
        if not engine or not hasattr(engine, "clear_gaming_mode"):
            raise HTTPException(status_code=503, detail="Bot motoru bagli degil")
        engine.clear_gaming_mode()
        return {"success": True, "active": False}

    @app.get("/api/export-csv")
    async def export_csv():
        import csv
        import io
        all_products = db.get_all_products()
        output = io.StringIO()
        output.write('\ufeff')
        writer = csv.writer(output, delimiter=';')

        def _csv_safe(val: Any) -> str:
            s = str(val or "")
            if s.startswith(("=", "+", "-", "@", "\t", "\r")):
                return "'" + s
            return s

        writer.writerow([
            "ID", "Magaza", "Urun Basligi", "Kategori",
            "Guncel Fiyat (TL)", "Normal Fiyat (TL)", "Kampanya Fiyati (TL)",
            "Kupon Indirimi (TL)", "Stok Durumu", "Son Kontrol", "Urun Linki"
        ])
        for p in all_products:
            writer.writerow([
                p.get("id"),
                _csv_safe(p.get("store") or "Diger"),
                _csv_safe(p.get("title") or ""),
                _csv_safe(p.get("category") or ""),
                f"{p.get('current_price') or 0:.2f}".replace('.', ','),
                f"{p.get('normal_price') or 0:.2f}".replace('.', ','),
                f"{p.get('campaign_price') or 0:.2f}".replace('.', ',') if p.get('campaign_price') else "",
                f"{p.get('coupon_discount') or 0:.2f}".replace('.', ',') if p.get('coupon_discount') else "",
                "Stokta" if p.get("is_in_stock") else "Tukendi",
                p.get("last_checked_at") or "",
                _csv_safe(p.get("url") or ""),
            ])
        csv_bytes = output.getvalue().encode('utf-8-sig')
        return Response(
            content=csv_bytes,
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=fiyat_alarm_urunler.csv"}
        )

    def _is_valid_http_url(u: str) -> bool:
        try:
            parsed = urlparse(u)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                return False
            host = (parsed.hostname or "").strip().lower().rstrip(".")
            if not host or "." not in host:
                return False
            if host in ("localhost", "ip6-localhost") or host.endswith((".local", ".internal", ".localhost")):
                return False
            # Reject all IP literals (loopback, private, link-local, metadata 169.254.x.x, etc.)
            try:
                ipaddress.ip_address(host)
                return False
            except ValueError:
                pass
            return True
        except Exception:
            return False

    @app.post("/api/bulk-add")
    async def bulk_add(req: BulkAddRequest):
        added = 0
        failed = 0
        for raw_u in req.urls:
            u = raw_u.strip()
            if not u or not _is_valid_http_url(u):
                failed += 1
                continue
            success = db.add_custom_target(url=u, category=req.category or "Toplu Ekleme", target_price=req.target_price)
            if success:
                added += 1
                if engine and hasattr(engine, "products"):
                    lock = getattr(engine, "_state_lock", None)
                    if lock:
                        with lock:
                            engine.products.append({
                                "url": u,
                                "category": req.category or "Toplu Ekleme",
                                "notify_restock": True,
                            })
                    else:
                        engine.products.append({
                            "url": u,
                            "category": req.category or "Toplu Ekleme",
                            "notify_restock": True,
                        })
            else:
                failed += 1
        return {"success": True, "added": added, "failed": failed, "total": len(req.urls)}

    @app.post("/api/add")
    async def add_target(req: AddTargetRequest):
        url_clean = req.url.strip()
        if not url_clean or not _is_valid_http_url(url_clean):
            raise HTTPException(status_code=400, detail="Geçersiz URL: Yalnızca http:// ve https:// bağlantıları kabul edilir.")

        success = db.add_custom_target(
            url=url_clean,
            category=req.category or "",
            target_price=req.target_price,
        )

        if engine:
            try:
                lock = getattr(engine, "_state_lock", None)
                slug_kw = urlparse(url_clean).path.strip("/").split("/")[-1].replace(".html", "").replace("-", " ").strip()
                item_obj = {
                    "url": url_clean,
                    "category": req.category or "Özel Takip",
                    "notify_restock": True,
                }
                alert_obj = None
                if req.target_price:
                    alert_obj = {
                        "keyword": slug_kw or url_clean,
                        "url": url_clean,
                        "max_price": req.target_price,
                        "label": "Web Panel Takibi",
                    }
                if lock:
                    with lock:
                        engine.products.append(item_obj)
                        if alert_obj:
                            engine.target_alerts.append(alert_obj)
                else:
                    engine.products.append(item_obj)
                    if alert_obj:
                        engine.target_alerts.append(alert_obj)
            except Exception as e:
                logger.debug(f"Engine listesine eklenirken hata: {e}")

        return {"success": success, "url": url_clean}

    return app


def start_dashboard_background(
    db: Database,
    engine: Optional[Any] = None,
    host: str = "127.0.0.1",
    port: int = 8080,
) -> Optional[threading.Thread]:
    """Launches FastAPI web dashboard as a daemon thread with ephemeral port support and graceful error handling."""
    try:
        host_norm = (host or "127.0.0.1").strip()
        allow_remote = os.environ.get("DASHBOARD_ALLOW_REMOTE", "").strip().lower() in ("1", "true", "yes")
        auth_tok = os.environ.get("DASHBOARD_AUTH_TOKEN", "").strip()
        if host_norm not in ("127.0.0.1", "localhost", "::1"):
            if not (allow_remote and auth_tok):
                logger.warning(
                    f"Güvenlik uyarısı: Web paneli '{host_norm}' adresi yerine '127.0.0.1' ile sınırlandırıldı "
                    "(uzak erişim için DASHBOARD_ALLOW_REMOTE=true ve DASHBOARD_AUTH_TOKEN gerekir)."
                )
                host = "127.0.0.1"

        import socket
        if port == 0:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind((host, 0))
                port = s.getsockname()[1]
        else:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    s.bind((host, port))
            except OSError as bind_err:
                logger.info(f"Web paneli portu ({host}:{port}) bağlanamıyor / kullanımda: {bind_err}")
                return None

        app = create_app(db=db, engine=engine)
        config = uvicorn.Config(app=app, host=host, port=port, log_level="warning", access_log=False)
        server = uvicorn.Server(config)
        if engine is not None:
            engine.dashboard_server = server
            engine.dashboard_port = port

        def _run_server():
            try:
                server.run()
            except (OSError, SystemExit):
                pass
            except Exception as e:
                logger.debug(f"Web paneli çalışma istisnası: {e}")

        thread = threading.Thread(target=_run_server, daemon=True, name="WebDashboardServer")
        thread.start()
        logger.info(f"🌐 Yerel Web Paneli başlatıldı: http://{host}:{port}")
        return thread
    except Exception as e:
        logger.warning(f"Web paneli başlatılamadı ({e})")
        return None
