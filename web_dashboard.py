"""
FastAPI Local Web Dashboard for Fiyat Alarm Botu.
Provides local browser monitoring, product search, live charts, and target management on 127.0.0.1:8080.
Runs non-blockingly as a background daemon thread.
"""

import logging
from pathlib import Path
import threading
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
import uvicorn

try:
    from .database import Database
    from .chart_generator import generate_price_chart
except (ImportError, ValueError):
    from database import Database
    from chart_generator import generate_price_chart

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


def create_app(db: Database, engine: Optional[Any] = None) -> FastAPI:
    """Factory creating configured FastAPI dashboard application."""
    app = FastAPI(title="Fiyat Alarm Botu Dashboard", docs_url="/docs", redoc_url=None)
    templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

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
        return templates.TemplateResponse(
            request=request,
            name="dashboard.html",
            context={
                "stats": stats,
                "stores": stores,
                "products": all_products[:150],
                "gaming_mode": gaming_mode_info,
            },
        )

    @app.get("/api/stats")
    async def get_stats():
        all_products = db.get_all_products()
        stores = sorted(list({p["store"] for p in all_products if p.get("store")}))
        top_discounts = db.get_top_discounts(limit=10, hours=24)
        return {
            "total_products": len(all_products),
            "stores_count": len(stores),
            "top_discounts": top_discounts,
        }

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
        writer.writerow([
            "ID", "Magaza", "Urun Basligi", "Kategori",
            "Guncel Fiyat (TL)", "Normal Fiyat (TL)", "Kampanya Fiyati (TL)",
            "Kupon Indirimi (TL)", "Stok Durumu", "Son Kontrol", "Urun Linki"
        ])
        for p in all_products:
            writer.writerow([
                p.get("id"),
                p.get("store") or "Diger",
                p.get("title") or "",
                p.get("category") or "",
                f"{p.get('current_price') or 0:.2f}".replace('.', ','),
                f"{p.get('normal_price') or 0:.2f}".replace('.', ','),
                f"{p.get('campaign_price') or 0:.2f}".replace('.', ',') if p.get('campaign_price') else "",
                f"{p.get('coupon_discount') or 0:.2f}".replace('.', ',') if p.get('coupon_discount') else "",
                "Stokta" if p.get("is_in_stock") else "Tukendi",
                p.get("last_checked_at") or "",
                p.get("url") or "",
            ])
        csv_bytes = output.getvalue().encode('utf-8-sig')
        return Response(
            content=csv_bytes,
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=fiyat_alarm_urunler.csv"}
        )

    @app.post("/api/bulk-add")
    async def bulk_add(req: BulkAddRequest):
        added = 0
        failed = 0
        for raw_u in req.urls:
            u = raw_u.strip()
            if not u or not u.startswith("http"):
                failed += 1
                continue
            success = db.add_custom_target(url=u, category=req.category or "Toplu Ekleme", target_price=req.target_price)
            if success:
                added += 1
                if engine and hasattr(engine, "products"):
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
        if not url_clean:
            raise HTTPException(status_code=400, detail="Geçersiz URL")

        success = db.add_custom_target(
            url=url_clean,
            category=req.category or "",
            target_price=req.target_price,
        )

        if engine:
            try:
                engine.products.append({
                    "url": url_clean,
                    "category": req.category or "Özel Takip",
                    "notify_restock": True,
                })
                if req.target_price:
                    engine.target_alerts.append({
                        "keyword": url_clean,
                        "max_price": req.target_price,
                        "label": "Web Panel Takibi",
                    })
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
    """Launches FastAPI web dashboard as a daemon thread."""
    try:
        import socket
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.3)
                if s.connect_ex((host, port)) == 0:
                    logger.info(f"Web paneli portu ({host}:{port}) zaten aktif/kullanimda.")
                    return None
        except Exception:
            pass

        app = create_app(db=db, engine=engine)
        config = uvicorn.Config(app=app, host=host, port=port, log_level="warning", access_log=False)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True, name="WebDashboardServer")
        thread.start()
        logger.info(f"🌐 Yerel Web Paneli başlatıldı: http://{host}:{port}")
        return thread
    except Exception as e:
        logger.warning(f"Web paneli başlatılamadı ({e})")
        return None
