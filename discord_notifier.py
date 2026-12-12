"""
Discord Webhook Notifier for Fiyat Alarm Botu.
Dispatches rich embedded price drops, glitch alerts, restocks, and target hits to Discord channels.
"""

from datetime import datetime, timezone
import logging
import re
import time
from typing import Any, Dict, List, Optional, Union
import requests

logger = logging.getLogger("fiyat_alarm_botu.discord_notifier")


def _mask_secrets(text: str) -> str:
    return re.sub(
        r"(https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/)[A-Za-z0-9_-]+",
        r"\1***",
        str(text or ""),
    )


class DiscordNotifier:
    """Manages outgoing Discord Webhook alerts."""

    COLOR_GLITCH = 0xE74C3C      # Red
    COLOR_VIP = 0xF1C40F         # Gold
    COLOR_HOT_DEAL = 0xE67E22    # Orange
    COLOR_NORMAL_DEAL = 0x2ECC71 # Green
    COLOR_RESTOCK = 0x3498DB     # Blue
    COLOR_TARGET = 0x9B59B6      # Purple

    def __init__(
        self,
        webhook_url: str = "",
        enabled: bool = False,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.webhook_url = (webhook_url or "").strip()
        self.enabled = bool(enabled)
        self.session = session or requests.Session()

    def is_configured(self) -> bool:
        """Returns True if webhook is enabled and valid URL is provided."""
        return bool(self.enabled and self.webhook_url and self.webhook_url.startswith("http"))

    @staticmethod
    def format_price(price: Optional[float]) -> str:
        """Formats price with Turkish thousand separators and TL currency suffix."""
        if price is None:
            return "N/A"
        try:
            val = float(price)
            if val.is_integer():
                return f"{int(val):,}".replace(",", ".") + " TL"
            formatted = f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            return f"{formatted} TL"
        except (ValueError, TypeError):
            return f"{price} TL"

    def _extract_product_info(self, product: Union[Dict[str, Any], Any]) -> Dict[str, Any]:
        """Extracts normalized fields from dictionary or ParsedProduct dataclass."""
        if isinstance(product, dict):
            return {
                "title": product.get("title", "İsimsiz Ürün"),
                "url": product.get("url", ""),
                "store": product.get("store", "Bilinmeyen Mağaza"),
                "category": product.get("category", ""),
                "current_price": product.get("current_price"),
                "coupon_discount": product.get("coupon_discount"),
                "coupon_description": product.get("coupon_description"),
                "installment_text": product.get("installment_text") or product.get("installment_info"),
            }
        return {
            "title": getattr(product, "title", "İsimsiz Ürün"),
            "url": getattr(product, "url", ""),
            "store": getattr(product, "store", "Bilinmeyen Mağaza"),
            "category": getattr(product, "category", ""),
            "current_price": getattr(product, "effective_price", getattr(product, "normal_price", None)),
            "coupon_discount": getattr(product, "coupon_discount", None),
            "coupon_description": getattr(product, "coupon_description", None),
            "installment_text": getattr(product, "installment_text", getattr(product, "installment_info", None)),
        }

    def _format_installment_line(self, info: Dict[str, Any], new_price: float) -> str:
        """Formats installment / interest-free breakdown line for Discord (Wooting only)."""
        custom_text = info.get("installment_text")
        if custom_text:
            return str(custom_text)

        title = (info.get("title") or "").lower()
        url = (info.get("url") or "").lower()
        is_wooting = "wooting" in title or "wooting" in url
        if not is_wooting:
            return ""

        store = (info.get("store") or "").lower()
        m3_val = round(new_price / 3.0, 2) if new_price > 0 else 0.0
        m6_val = round(new_price / 6.0, 2) if new_price > 0 else 0.0
        monthly_3 = self.format_price(m3_val)
        monthly_6 = self.format_price(m6_val)

        if "n11" in store:
            return f"Peşin Fiyatına 3 Taksit (Aylık ~{monthly_3})"
        elif "trendyol" in store:
            return f"Peşin Fiyatına 3-6 Taksit (Aylık 3x ~{monthly_3} / 6x ~{monthly_6})"
        elif "hepsiburada" in store:
            return f"Peşin Fiyatına 3-6 Taksit (Anlaşmalı Kartlar - Aylık ~{monthly_3})"
        elif "gaming.gen" in store or "laptop.com" in store:
            return "Vade farksız taksit yok (Tüm kartlarda faizli)"
        elif "amazon" in store:
            return f"Peşin Fiyatına 3-6 Taksit (Prime / Anlaşmalı Kartlar - Aylık ~{monthly_3})"
        elif "teknosa" in store or "idefix" in store:
            return f"Peşin Fiyatına 3 Taksit (Anlaşmalı Kartlar - Aylık ~{monthly_3})"
        else:
            return f"Peşin Fiyatına 3 Taksit (Aylık ~{monthly_3})"

    def send_embed(self, embed: Dict[str, Any]) -> bool:
        """Sends a single Discord embed payload."""
        if not self.is_configured():
            return False

        if "footer" not in embed:
            embed["footer"] = {"text": "Fiyat Alarm Botu • Otomatik Fırsat Takipçisi"}
        if "timestamp" not in embed:
            embed["timestamp"] = datetime.now(timezone.utc).isoformat()

        payload = {"embeds": [embed]}
        max_retries = 3
        for attempt in range(1, max_retries + 1):
            try:
                resp = self.session.post(self.webhook_url, json=payload, timeout=10)
                if resp.status_code in (200, 204):
                    return True
                if resp.status_code == 429 and attempt < max_retries:
                    retry_after = 1.0
                    try:
                        data = resp.json()
                        retry_after = float(data.get("retry_after", 1.0))
                        if retry_after > 100:  # Discord occasionally sends ms
                            retry_after /= 1000.0
                    except Exception:
                        try:
                            retry_after = float(resp.headers.get("Retry-After", 1.0))
                        except Exception:
                            retry_after = 1.0
                    time.sleep(min(max(retry_after, 0.2), 10.0))
                    continue
                logger.warning(f"Discord webhook hatası (HTTP {resp.status_code}): {_mask_secrets(resp.text)}")
                return False
            except Exception as e:
                if attempt < max_retries:
                    time.sleep(0.5 * attempt)
                    continue
                logger.debug(f"Discord webhook gönderilemedi: {_mask_secrets(str(e))}")
                return False
        return False

    def send_price_drop(
        self,
        product: Union[Dict[str, Any], Any],
        old_price: float,
        new_price: float,
        is_lowest: bool = False,
        is_glitch: bool = False,
        is_all_time_low: bool = False,
        cross_store_matches: Optional[List[Dict[str, Any]]] = None,
        is_vip: bool = False,
    ) -> bool:
        """Constructs and delivers a rich Discord embed for price drops."""
        if not self.is_configured():
            return False

        embed = self.build_price_drop_embed(
            product=product,
            old_price=old_price,
            new_price=new_price,
            is_glitch=is_glitch,
            is_vip=is_vip,
            is_all_time_low=is_all_time_low,
            cross_store_matches=cross_store_matches,
        )
        return self.send_embed(embed)

    def send_restock(self, product: Union[Dict[str, Any], Any]) -> bool:
        """Sends restock alert embed."""
        if not self.is_configured():
            return False

        info = self._extract_product_info(product)
        price_str = self.format_price(info.get("current_price"))
        embed = {
            "title": f"📦 [STOKTA] {info['title']}"[:256],
            "url": info["url"],
            "color": self.COLOR_RESTOCK,
            "fields": [
                {"name": "Mağaza", "value": info["store"], "inline": True},
                {"name": "Güncel Fiyat", "value": price_str, "inline": True},
            ],
        }
        return self.send_embed(embed)

    def send_target_alert(
        self,
        product: Union[Dict[str, Any], Any],
        target_price: float,
        current_price: Optional[float] = None,
    ) -> bool:
        """Sends target price hit alert embed."""
        if not self.is_configured():
            return False

        info = self._extract_product_info(product)
        eff_price = current_price or info.get("current_price") or 0.0
        embed = {
            "title": f"🎯 [HEDEF FİYAT YAKALANDI] {info['title']}"[:256],
            "url": info["url"],
            "color": self.COLOR_TARGET,
            "fields": [
                {"name": "Hedeflenen Fiyat", "value": self.format_price(target_price), "inline": True},
                {"name": "Yakalanan Fiyat", "value": f"**{self.format_price(eff_price)}**", "inline": True},
                {"name": "Mağaza", "value": info["store"], "inline": True},
            ],
        }
        return self.send_embed(embed)

    def send_hardware_drift(
        self,
        product: Union[Dict[str, Any], Any],
        old_spec: Optional[Union[Dict[str, Any], str]],
        new_spec: Optional[Union[Dict[str, Any], str]],
        changes: List[str],
        new_price: float,
        old_price: Optional[float] = None,
    ) -> bool:
        """Sends hardware component swap notification embed to Discord."""
        if not self.is_configured():
            return False
        info = self._extract_product_info(product)
        change_txt = ", ".join(changes) if changes else "Bileşen Değişikliği"
        fields = [
            {"name": "Değişiklik", "value": change_txt[:1024], "inline": False},
            {"name": "Güncel Fiyat", "value": f"**{self.format_price(new_price)}**", "inline": True},
            {"name": "Mağaza", "value": info["store"], "inline": True},
        ]
        if old_price and old_price > 0:
            fields.append({"name": "Önceki Fiyat", "value": self.format_price(old_price), "inline": True})
        embed = {
            "title": f"🔧 [DONANIM DEĞİŞİMİ] {info['title']}"[:256],
            "url": info["url"],
            "color": self.COLOR_VIP,
            "fields": fields,
        }
        return self.send_embed(embed)

    def build_price_drop_embed(
        self,
        product: Union[Dict[str, Any], Any],
        old_price: float,
        new_price: float,
        is_glitch: bool = False,
        is_vip: bool = False,
        is_all_time_low: bool = False,
        cross_store_matches: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        info = self._extract_product_info(product)
        saving_tl = max(0.0, old_price - new_price)
        discount_pct = (saving_tl / old_price * 100.0) if old_price > 0 else 0.0

        if is_glitch:
            title = f"🚨🚨🚨 [FİYAT HATASI / GLITCH] {info['title']}"
            color = self.COLOR_GLITCH
        elif is_vip:
            title = f"⭐ [VIP TAKİP] {info['title']}"
            color = self.COLOR_VIP
        elif is_all_time_low:
            title = f"🔥 [ATL / DİP FİYAT] {info['title']}"
            color = self.COLOR_HOT_DEAL
        elif discount_pct >= 20.0 or saving_tl >= 1000.0:
            title = f"🔥 [SICAK FIRSAT] {info['title']}"
            color = self.COLOR_HOT_DEAL
        else:
            title = f"📉 [FIRSAT] {info['title']}"
            color = self.COLOR_NORMAL_DEAL

        fields = [
            {"name": "Eski Fiyat", "value": f"~~{self.format_price(old_price)}~~", "inline": True},
            {"name": "Yeni Fiyat", "value": f"**{self.format_price(new_price)}**", "inline": True},
            {"name": "Kazanç", "value": f"**{self.format_price(saving_tl)}** (%{discount_pct:.1f})", "inline": True},
            {"name": "Mağaza", "value": info["store"], "inline": True},
        ]
        if info["category"]:
            fields.append({"name": "Kategori", "value": info["category"], "inline": True})
        if info.get("coupon_discount") and float(info["coupon_discount"]) > 0:
            c_val = float(info["coupon_discount"])
            c_desc = info.get("coupon_description") or "Kupon İndirimi"
            fields.append({
                "name": "🎟️ Kupon Fırsatı",
                "value": f"-{self.format_price(c_val)} ({c_desc})",
                "inline": True
            })

        installment_line = self._format_installment_line(info, new_price)
        if installment_line:
            fields.append({
                "name": "💳 Taksit Fırsatı",
                "value": installment_line,
                "inline": False
            })

        if cross_store_matches:
            valid_matches = [
                m for m in cross_store_matches
                if isinstance(m, dict)
                and m.get("price") is not None
                and float(m["price"]) > 0
                and (new_price <= 0 or float(m["price"]) <= max(old_price * 1.35, new_price * 1.35))
            ]
            if valid_matches:
                market_parts = [f"**{m['store']}**: {self.format_price(m['price'])}" for m in valid_matches]
                fields.append({
                    "name": "Piyasa Kıyaslama",
                    "value": " | ".join(market_parts),
                    "inline": False,
                })

        return {
            "title": title[:256],
            "url": info["url"],
            "color": color,
            "fields": fields,
        }
