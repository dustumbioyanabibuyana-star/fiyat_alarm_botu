"""
Price History Analytics and Fake Discount Detection for Fiyat Alarm Botu v2.
Analyzes rolling historical price medians to distinguish genuine deals
from artificial price spikes and deceptive retailer discount tactics.
Provides ultra-compact, high-velocity badges for instant Telegram comprehension.
"""

from datetime import datetime
import statistics
from typing import Any, Dict, List, Optional

try:
    from .database import Database
except (ImportError, ValueError):
    try:
        from database import Database
    except (ImportError, ValueError):
        from fiyat_alarm_botu.database import Database

TR_MONTHS = {
    1: "Oca", 2: "Şub", 3: "Mar", 4: "Nis", 5: "May", 6: "Haz",
    7: "Tem", 8: "Ağu", 9: "Eyl", 10: "Eki", 11: "Kas", 12: "Ara"
}


def _safe_price(val: Any) -> Optional[float]:
    """Safely parses price to positive float, returning None for non-numeric, zero, or negative values."""
    try:
        f = float(val)
        return f if f > 0 else None
    except (ValueError, TypeError):
        return None


def parse_dt(date_val: Any) -> Optional[datetime]:
    """Safely converts an ISO or SQLite string timestamp to a datetime object."""
    if not date_val:
        return None
    if isinstance(date_val, datetime):
        return date_val
    if isinstance(date_val, str):
        try:
            clean_str = date_val.replace("Z", "").split(".")[0]
            if "T" in clean_str:
                return datetime.strptime(clean_str, "%Y-%m-%dT%H:%M:%S")
            return datetime.strptime(clean_str, "%Y-%m-%d %H:%M:%S")
        except Exception:
            try:
                return datetime.fromisoformat(date_val)
            except Exception:
                return None
    return None


def format_tr_date(date_val: Any) -> str:
    """Formats a datetime/string timestamp into clean Turkish day-month format ('11 Eki')."""
    dt = parse_dt(date_val)
    if not dt:
        return ""
    m_name = TR_MONTHS.get(dt.month, "")
    return f"{dt.day} {m_name}".strip()


def format_price_tr(price: Optional[float]) -> str:
    """Formats numeric price into standard Turkish representation with dot thousands separator."""
    if price is None:
        return "0 TL"
    try:
        val = float(price)
    except (ValueError, TypeError):
        return "0 TL"
    if round(val, 2).is_integer():
        int_val = int(round(val))
        return f"{int_val:,}".replace(",", ".") + " TL"
    else:
        return f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " TL"


def analyze_discount(
    db: Database,
    product_id: int,
    new_price: float,
    claimed_old_price: float,
    cross_store_matches: Optional[List[Dict[str, Any]]] = None,
    exclude_current: bool = True,
    akakce_benchmark: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Evaluates whether a reported price decrease represents a genuine discount
    or an artificial price hike disguised as a promotional campaign.
    Also produces an ultra-compact single-line badge for instant Telegram comprehension.
    """
    now = datetime.now()
    history = db.get_product_history(product_id)
    valid_history = [
        h for h in history if h.get("price") and float(h["price"]) > 0
    ]

    # Exclude current new_price snapshot if it was already recorded in DB
    prior_history: List[Dict[str, Any]] = []
    found_current = False
    for h in reversed(valid_history):
        h_price = float(h["price"])
        h_dt = parse_dt(h.get("recorded_at"))
        if (
            exclude_current
            and not found_current
            and abs(h_price - new_price) < 0.001
            and (h_dt is None or abs((now - h_dt).total_seconds()) < 120)
        ):
            found_current = True
            continue
        prior_history.append(h)
    prior_history.reverse()

    baseline_history = prior_history if (exclude_current and len(prior_history) >= 3) else valid_history
    recorded_prices: List[float] = [float(h["price"]) for h in baseline_history]
    if not recorded_prices:
        recorded_prices = [claimed_old_price, new_price]

    median_price = float(statistics.median(recorded_prices))
    min_recorded = min(recorded_prices)
    max_recorded = max(recorded_prices)
    all_time_lowest = min(min_recorded, new_price)

    # 1. Enforce minimum history threshold before declaring fake discount
    if len(valid_history) < 3:
        return {
            "product_id": product_id,
            "new_price": new_price,
            "claimed_old_price": claimed_old_price,
            "median_price": median_price,
            "median_type": "store",
            "all_time_lowest": all_time_lowest,
            "max_recorded": max_recorded,
            "is_fake": False,
            "real_discount_pct": 0.0,
            "verdict": "🆕 <b>YENİ ÜRÜN:</b> Fiyat takibi başlatıldı.",
            "compact_badge": "🆕 <b>YENİ ÜRÜN:</b> Fiyat takibi başlatıldı",
            "history_count": len(valid_history),
        }

    # Prior history stats (excluding the current observation)
    prior_prices = [float(h["price"]) for h in prior_history]
    min_prior = min(prior_prices) if prior_prices else min_recorded

    # Check for artificial spike / fake discount:
    # 1. Claimed old price was inflated > 10% above regular median
    # 2. New price is still greater than or equal to the regular median
    is_fake = False
    verdict = ""
    real_discount_pct = 0.0

    if claimed_old_price > (median_price * 1.10) and new_price >= median_price:
        is_fake = True
        diff = new_price - median_price
        if diff > 0.01:
            diff_str = f"+{diff:,.2f} TL"
            verdict = (
                f"⚠️ <b>ŞÜPHELİ / SUNİ İNDİRİM:</b> Mağaza liste fiyatını suni olarak şişirmiş! "
                f"İndirimli denen fiyat ({new_price:,.2f} TL), normal mağaza medyanına ({median_price:,.2f} TL) göre {diff_str} seviyesinde."
            )
        else:
            verdict = (
                "⚠️ <b>ŞÜPHELİ / SUNİ İNDİRİM:</b> Liste fiyatı suni olarak yüksek tutulmuş, ürün standart medyan seviyesinde."
            )
    elif new_price < median_price:
        is_fake = False
        real_saving = median_price - new_price
        real_discount_pct = (real_saving / median_price * 100.0) if median_price > 0 else 0.0
        verdict = (
            f"✅ <b>GERÇEK FIRSAT:</b> Ürün normal mağaza medyan fiyatından ({median_price:,.2f} TL) "
            f"%{real_discount_pct:.1f} daha ucuza düştü!"
        )
    else:
        is_fake = False
        real_discount_pct = 0.0
        verdict = "⚖️ <b>NORMAL FİYAT:</b> Fiyat geçmiş medyan mağaza seviyesinde."

    # -------------------------------------------------------------
    # Akakce Market Benchmark Verification Override
    # -------------------------------------------------------------
    if akakce_benchmark and isinstance(akakce_benchmark, dict):
        akakce_lowest = _safe_price(akakce_benchmark.get("lowest_price"))
        sellers = int(akakce_benchmark.get("seller_count", 1))
        if akakce_benchmark.get("is_cheaper_than_store") and akakce_lowest is not None:
            is_fake = True
            verdict = (
                f"⚠️ <b>AKAKÇE UYARISI:</b> Piyasada daha ucuz satıcılar var! "
                f"Akakçe en ucuz: {format_price_tr(akakce_lowest)} ({sellers} satıcı). "
                f"Mağaza fiyatı ({format_price_tr(new_price)}) piyasa tabanının üstünde."
            )
        elif akakce_benchmark.get("is_store_lowest") and akakce_lowest is not None:
            is_fake = False
            verdict = (
                f"🏆 <b>PİYASA REKORU:</b> Akakçe dahil tüm piyasanın en ucuzu! "
                f"(Akakçe taban fiyatı: {format_price_tr(akakce_lowest)})"
            )

    # -------------------------------------------------------------
    # Compact Single-Line Badge Generation
    # -------------------------------------------------------------
    compact_badge = ""

    # Find the historical entry with the lowest price
    min_entry = min(valid_history, key=lambda h: float(h["price"])) if valid_history else None
    lowest_date_str = format_tr_date(min_entry.get("recorded_at")) if min_entry else ""

    if akakce_benchmark and akakce_benchmark.get("is_cheaper_than_store"):
        akakce_lowest = _safe_price(akakce_benchmark.get("lowest_price"))
        sellers = int(akakce_benchmark.get("seller_count", 1))
        compact_badge = f"⚠️ <b>AKAKÇE UYARISI:</b> Piyasada daha ucuz! En ucuz: {format_price_tr(akakce_lowest)} ({sellers} satıcı)"
    elif akakce_benchmark and akakce_benchmark.get("is_store_lowest"):
        akakce_lowest = _safe_price(akakce_benchmark.get("lowest_price"))
        compact_badge = f"🏆 <b>TÜM PİYASANIN EN UCUZU (AKAKÇE REKORU):</b> Akakçe dahil piyasa tabanından daha ucuz! (Piyasa dip: {format_price_tr(akakce_lowest)})"
    elif akakce_benchmark and akakce_benchmark.get("lowest_price") and not is_fake:
        akakce_lowest = _safe_price(akakce_benchmark.get("lowest_price"))
        compact_badge = f"✅ <b>PİYASAYLA UYUMLU:</b> Akakçe dip seviyesinde ({format_price_tr(akakce_lowest)})"
    elif is_fake:
        diff = new_price - median_price
        if diff > 0.01:
            status_text = f"Normalden pahalı (+{format_price_tr(diff)})"
        else:
            status_text = "Normal medyan fiyatta"

        if min_recorded < median_price and lowest_date_str:
            compact_badge = (
                f"⚠️ <b>SAHTE İNDİRİM:</b> {status_text} | "
                f"Gerçek dip: {format_price_tr(min_recorded)} ({lowest_date_str})"
            )
        else:
            compact_badge = (
                f"⚠️ <b>SAHTE İNDİRİM:</b> {status_text} | "
                f"Mağaza medyanı: {format_price_tr(median_price)}"
            )
    elif new_price >= median_price:
        compact_badge = f"⚖️ <b>NORMAL FİYAT:</b> Mağaza medyanı {format_price_tr(median_price)}"
    else:
        # Genuine deal strictly below median: determine if All-Time Low, Window Low, or Returning Low
        cheaper_market = []
        if cross_store_matches:
            cheaper_market = [
                m for m in cross_store_matches
                if isinstance(m, dict) and _safe_price(m.get("price")) is not None and _safe_price(m.get("price")) <= (new_price + 0.50)
            ]

        if cheaper_market:
            cheapest = min(cheaper_market, key=lambda m: float(m["price"]))
            c_store = cheapest.get("store", "Piyasa")
            c_price = format_price_tr(float(cheapest["price"]))
            compact_badge = f"🏷️ <b>MAĞAZA DİBİ:</b> Bu mağazadaki en düşük fiyat! (Piyasada daha uygun: {c_store} {c_price})"
        elif not prior_prices or new_price < (min_prior - 0.01):
            compact_badge = "🏆 <b>REKOR DİP:</b> Tüm zamanların en ucuzu!"
        elif new_price <= (min_prior + 0.01):
            min_prior_entry = min(prior_history, key=lambda h: float(h["price"])) if prior_history else min_entry
            min_dt = parse_dt(min_prior_entry.get("recorded_at")) if min_prior_entry else None
            days_ago = (now - min_dt).days if min_dt else 0
            prior_date_str = format_tr_date(min_dt)
            if days_ago >= 1 and prior_date_str:
                compact_badge = f"🏆 <b>REKOR DİP:</b> En son {days_ago} gün önce ({prior_date_str}) bu fiyattaydı!"
            else:
                compact_badge = "🏆 <b>REKOR DİP:</b> Tüm zamanların en ucuzu!"
        else:
            # new_price > min_prior: check when was the last time price <= new_price in prior_history
            lower_entries = [
                h for h in prior_history
                if float(h["price"]) <= new_price and parse_dt(h.get("recorded_at"))
            ]
            if lower_entries:
                most_recent_lower = max(
                    lower_entries, key=lambda h: parse_dt(h.get("recorded_at"))
                )
                dt_lower = parse_dt(most_recent_lower.get("recorded_at"))
                days_ago = (now - dt_lower).days if dt_lower else 0
                date_str = format_tr_date(dt_lower)
                if days_ago >= 7 and date_str:
                    compact_badge = f"🏆 <b>REKOR DİP:</b> Son {days_ago} günün en ucuzu! (Önceki dip: {date_str})"
                elif days_ago >= 1 and date_str:
                    compact_badge = f"💎 <b>DİP FİYAT:</b> En son {days_ago} gün önce ({date_str}) bu fiyattaydı"
                else:
                    compact_badge = f"💎 <b>DİP FİYAT:</b> Normal medyanın %{real_discount_pct:.1f} altında"
            else:
                # Never saw a price this low in prior historical tracking window
                first_dt = min(
                    (parse_dt(h.get("recorded_at")) for h in prior_history if parse_dt(h.get("recorded_at"))),
                    default=None
                )
                days_tracked = (now - first_dt).days if first_dt else 0
                if days_tracked >= 7:
                    compact_badge = f"🏆 <b>REKOR DİP:</b> Son {days_tracked} günün en ucuzu!"
                else:
                    compact_badge = "🏆 <b>REKOR DİP:</b> Tüm zamanların en ucuzu!"

    return {
        "product_id": product_id,
        "new_price": new_price,
        "claimed_old_price": claimed_old_price,
        "median_price": median_price,
        "median_type": "store",
        "all_time_lowest": all_time_lowest,
        "max_recorded": max_recorded,
        "is_fake": is_fake,
        "real_discount_pct": real_discount_pct,
        "verdict": verdict,
        "compact_badge": compact_badge,
        "history_count": len(recorded_prices),
    }
