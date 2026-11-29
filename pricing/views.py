from collections import namedtuple
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import StringIO
import time as _time

from django.conf import settings
from django.db.models import Max
from django.shortcuts import render
from django.utils import timezone

from market.models import GRADE_MULT, Crop

from . import services
from .models import MandiPrice

# Lightweight row used by the "Latest by mandi" table
_MarketRow = namedtuple("_MarketRow", ["market", "date", "modal_price"])

_REAL_SOURCES = ("data.gov.in", "agmarknet")
_last_fetch_attempt = 0.0


def _auto_fetch_today():
    """If an API key is configured and we have no real prices for today, fetch now.

    Uses a 15-minute cooldown after a failed/empty attempt so page loads stay fast.
    """
    global _last_fetch_attempt
    api_key = getattr(settings, "DATA_GOV_API_KEY", "").strip()
    if not api_key:
        return
    today = timezone.localdate()
    if MandiPrice.objects.filter(date=today, source__in=_REAL_SOURCES).exists():
        return
    now = _time.monotonic()
    if _last_fetch_attempt and (now - _last_fetch_attempt) < 900:
        return
    _last_fetch_attempt = now
    from django.core.management import call_command
    try:
        call_command("fetch_prices", days=1, stdout=StringIO(), stderr=StringIO())
    except (SystemExit, Exception):
        pass


def _markets_for_crop(crop):
    """Return 'Latest by mandi' rows for a crop.

    Priority:
    1. Real Agmarknet / data.gov.in prices for this crop → show actual dates & prices.
    2. Sample prices fallback → apply deterministic daily drift (±4 %) dated today.
    """
    real_qs = (
        MandiPrice.objects
        .filter(crop=crop, source__in=_REAL_SOURCES)
        .order_by("-date", "market")
    )
    if real_qs.exists():
        return [_MarketRow(r.market, r.date, r.modal_price) for r in real_qs[:15]]

    # --- simulated: latest sample prices + daily drift ---
    today = timezone.localdate()
    last = MandiPrice.objects.filter(crop=crop).aggregate(m=Max("date"))["m"]
    if not last:
        return []

    rows = (
        MandiPrice.objects
        .filter(crop=crop, date__gte=last - timedelta(days=6))
        .order_by("market", "-date")
    )
    seen: set[str] = set()
    result = []
    for r in rows:
        if r.market in seen:
            continue
        seen.add(r.market)
        seed = today.toordinal() + (hash(r.market) & 0xFFFF)
        drift_pct = (seed % 9) - 4
        multiplier = Decimal("1") + Decimal(drift_pct) / Decimal("100")
        price = (r.modal_price * multiplier).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        result.append(_MarketRow(r.market, today, price))
    return result


def insights(request):
    _auto_fetch_today()

    crops = list(Crop.objects.filter(prices__isnull=False).distinct().order_by("name"))
    crop = None
    if request.GET.get("crop", "").isdigit():
        crop = next((c for c in crops if c.pk == int(request.GET["crop"])), None)
    crop = crop or (crops[0] if crops else None)
    fc = services.forecast(crop.pk) if crop else None
    markets = _markets_for_crop(crop) if crop else []

    real_latest = (
        MandiPrice.objects
        .filter(source__in=_REAL_SOURCES)
        .order_by("-date")
        .values("date", "source")
        .first()
    )
    price_freshness = real_latest["date"] if real_latest else None
    price_data_source = real_latest["source"] if real_latest else "sample"

    return render(request, "pricing/insights.html", {
        "crops": crops,
        "crop": crop,
        "fc": fc,
        "markets": markets,
        "price_freshness": price_freshness,
        "price_data_source": price_data_source,
    })


def price_hint(request):
    """HTMX fragment shown beside the 'crop' dropdown on the listing form."""
    crop = Crop.objects.filter(pk=request.GET.get("crop") or 0).first()
    ctx = {"crop": crop}
    if crop:
        q = services.current_price_map().get(crop.pk)
        if q:
            per_kg = q / 100
            ctx.update(quintal=q, per_kg=per_kg,
                       bands=[(g, (per_kg * m).quantize(Decimal("0.01"))) for g, m in GRADE_MULT.items()])
    return render(request, "pricing/_hint.html", ctx)
