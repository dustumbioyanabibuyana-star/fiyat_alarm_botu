"""
Visual Price History Chart Generator for Fiyat Alarm Botu v2.
Renders sleek, dark-themed price trend charts using Matplotlib (Agg backend)
and returns PNG binary bytes optimized for direct Telegram photo dispatch and Web Dashboard.
"""

from datetime import datetime
import io
import threading
from typing import Any, Dict, List
import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker

_chart_lock = threading.Lock()

# Typography font priority: Segoe UI on Windows, Inter / Arial / DejaVu Sans fallback
plt.rcParams["font.sans-serif"] = ["Segoe UI", "Inter", "Arial", "DejaVu Sans", "sans-serif"]
plt.rcParams["font.family"] = "sans-serif"


def format_lira(val: float, pos: Any = None) -> str:
    """Formats numeric axis value into Turkish Lira string (e.g. 58.000 ₺)."""
    return f"{int(round(val)):,} ₺".replace(",", ".")


def generate_price_chart(
    product: Dict[str, Any],
    history: List[Dict[str, Any]]
) -> bytes:
    """
    Renders a high-resolution dark SaaS price history graph.
    Highlights current price, all-time record low, and historical trend.
    Returns raw PNG image bytes.
    """
    # Extract timestamps and prices
    dates: List[datetime] = []
    prices: List[float] = []

    for entry in history:
        raw_date = entry.get("recorded_at") or entry.get("first_seen_at")
        price = float(entry.get("price") or entry.get("current_price") or 0.0)
        if price <= 0:
            continue

        if isinstance(raw_date, datetime):
            dt = raw_date
        elif isinstance(raw_date, str):
            try:
                # Handle ISO 8601 or standard SQLite format
                clean_date = raw_date.replace("T", " ").split(".")[0].strip()
                if len(clean_date) == 10:
                    dt = datetime.strptime(clean_date, "%Y-%m-%d")
                else:
                    dt = datetime.strptime(clean_date, "%Y-%m-%d %H:%M:%S")
            except Exception:
                dt = datetime.now()
        else:
            dt = datetime.now()

        dates.append(dt)
        prices.append(price)

    # Ensure chronological order
    if len(dates) > 1:
        sorted_pairs = sorted(zip(dates, prices), key=lambda x: x[0])
        dates = [p[0] for p in sorted_pairs]
        prices = [p[1] for p in sorted_pairs]

    # If only 1 data point or empty, duplicate point slightly offset in time for a visible line
    if len(dates) == 1:
        dates.insert(0, datetime.fromtimestamp(dates[0].timestamp() - 3600 * 24))
        prices.insert(0, prices[0])
    elif not dates:
        now = datetime.now()
        fallback_price = float(product.get("current_price") or product.get("normal_price") or 0.0)
        dates = [datetime.fromtimestamp(now.timestamp() - 3600 * 24), now]
        prices = [fallback_price, fallback_price]

    with _chart_lock:
        # Plot styling - Widescreen HD format (1920x992)
        plt.style.use("dark_background")
        fig, ax = plt.subplots(figsize=(12, 6.2), dpi=160, facecolor="#0b0f17")
        try:
            ax.set_facecolor("#0f172a")

            # Headroom calculation for annotations and legend
            min_p = min(prices)
            max_p = max(prices)
            y_range = max_p - min_p
            base_y = max(0.0, min_p * 0.96)

            if y_range > 0:
                ax.set_ylim(max(0.0, min_p - y_range * 0.18), max_p + y_range * 0.22)
            else:
                if max_p > 0:
                    ax.set_ylim(max_p * 0.90, max_p * 1.15)
                else:
                    ax.set_ylim(0.0, 100.0)

            # 3-tier radiant glow fills beneath price curve
            ax.fill_between(dates, prices, base_y, color="#06b6d4", alpha=0.03, zorder=2)
            ax.fill_between(dates, prices, base_y, color="#06b6d4", alpha=0.07, zorder=2)
            ax.fill_between(dates, prices, base_y, color="#06b6d4", alpha=0.14, zorder=2)

            # Primary price trajectory line with rounded joins
            ax.plot(
                dates,
                prices,
                color="#06b6d4",
                linewidth=3.0,
                solid_capstyle="round",
                solid_joinstyle="round",
                label="Fiyat",
                zorder=3,
            )

            # Subtle micro-dots for intermediate history points
            if len(dates) > 2:
                ax.scatter(dates[:-1], prices[:-1], color="#0891b2", s=28, alpha=0.6, zorder=4)

            # Lowest price milestone & latest price badges
            lowest = min(prices)
            lowest_idx = prices.index(lowest)
            lowest_date = dates[lowest_idx]
            curr_price = prices[-1]
            curr_date = dates[-1]
            is_current_lowest = abs(curr_price - lowest) < 0.01

            # Baseline horizontal reference for dip
            ax.axhline(
                y=lowest,
                color="#10b981",
                linestyle="--",
                linewidth=1.2,
                alpha=0.65,
                label=f"Dip Fiyat: {format_lira(lowest)}",
                zorder=2,
            )

            badge_font = ["DejaVu Sans", "Segoe UI", "sans-serif"]

            if is_current_lowest:
                # Unified milestone badge if current price is also record lowest
                ax.scatter([curr_date], [curr_price], color="#10b981", s=200, alpha=0.25, zorder=5)
                ax.scatter([curr_date], [curr_price], color="#10b981", s=80, zorder=6)
                ax.scatter([curr_date], [curr_price], color="#ffffff", s=24, zorder=7)
                ax.annotate(
                    f" ★ Güncel & Dip Fiyat: {format_lira(curr_price)} ",
                    (curr_date, curr_price),
                    textcoords="offset points",
                    xytext=(-15, 18),
                    ha="right",
                    fontsize=10.0,
                    fontweight="bold",
                    fontfamily=badge_font,
                    color="#6ee7b7",
                    bbox=dict(
                        boxstyle="round,pad=0.4,rounding_size=0.3",
                        fc="#064e3b",
                        ec="#10b981",
                        lw=1.2,
                        alpha=0.95,
                    ),
                    zorder=8,
                )
            else:
                # Dip price badge
                if lowest_idx == 0:
                    dip_ha = "left"
                    dip_xytext = (10, -22)
                elif lowest_idx == len(dates) - 1:
                    dip_ha = "right"
                    dip_xytext = (-10, -22)
                else:
                    dip_ha = "center"
                    dip_xytext = (0, -22)

                ax.scatter([lowest_date], [lowest], color="#10b981", s=80, zorder=5)
                ax.scatter([lowest_date], [lowest], color="#ffffff", s=22, zorder=6)
                ax.annotate(
                    f" ★ Dip: {format_lira(lowest)} ",
                    (lowest_date, lowest),
                    textcoords="offset points",
                    xytext=dip_xytext,
                    ha=dip_ha,
                    fontsize=9.5,
                    fontweight="bold",
                    fontfamily=badge_font,
                    color="#6ee7b7",
                    bbox=dict(
                        boxstyle="round,pad=0.35,rounding_size=0.3",
                        fc="#064e3b",
                        ec="#10b981",
                        lw=1.0,
                        alpha=0.9,
                    ),
                    zorder=8,
                )

                # Latest price glowing pulse badge
                ax.scatter([curr_date], [curr_price], color="#06b6d4", s=200, alpha=0.25, zorder=5)
                ax.scatter([curr_date], [curr_price], color="#06b6d4", s=80, zorder=6)
                ax.scatter([curr_date], [curr_price], color="#ffffff", s=24, zorder=7)
                ax.annotate(
                    f" ● Güncel: {format_lira(curr_price)} ",
                    (curr_date, curr_price),
                    textcoords="offset points",
                    xytext=(-15, 18),
                    ha="right",
                    fontsize=10.0,
                    fontweight="bold",
                    fontfamily=badge_font,
                    color="#e0f2fe",
                    bbox=dict(
                        boxstyle="round,pad=0.4,rounding_size=0.3",
                        fc="#0f172a",
                        ec="#06b6d4",
                        lw=1.2,
                        alpha=0.95,
                    ),
                    zorder=8,
                )

            # Formatting axes and labels
            store_name = product.get("store") or "Fiyat Alarm Botu"
            title_text = product.get("title") or "Ürün Fiyat Geçmişi"
            if len(title_text) > 55:
                title_text = title_text[:52] + "..."

            ax.set_title(
                f"[{store_name}] {title_text}",
                fontsize=13.0,
                fontweight="bold",
                color="#f8fafc",
                pad=18,
                loc="left",
            )

            ax.yaxis.set_major_formatter(ticker.FuncFormatter(format_lira))
            ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m"))
            fig.autofmt_xdate(rotation=0, ha="center")

            # Minimalist spines: top and right hidden, left and bottom subtle #334155
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.spines["left"].set_color("#334155")
            ax.spines["left"].set_linewidth(0.8)
            ax.spines["bottom"].set_color("#334155")
            ax.spines["bottom"].set_linewidth(0.8)

            # Horizontal-only dashed grid lines
            ax.grid(True, axis="y", linestyle="--", alpha=0.12, color="#64748b", zorder=1)
            ax.tick_params(colors="#94a3b8", labelsize=10.0, length=4)

            ax.legend(
                loc="upper left",
                frameon=True,
                facecolor="#1e293b",
                edgecolor="#334155",
                fontsize=9.5,
                labelcolor="#cbd5e1",
            )

            plt.tight_layout()

            buf = io.BytesIO()
            fig.savefig(buf, format="png", bbox_inches="tight", facecolor=fig.get_facecolor())
            return buf.getvalue()
        finally:
            plt.close(fig)
