from .i18n import LANGS, STRINGS


def site(request):
    """Runs for every template: language labels `t`, current `lang`, cart size, and price freshness."""
    lang = request.session.get("lang", "en")
    if lang not in STRINGS:
        lang = "en"
    labels = {**STRINGS["en"], **STRINGS[lang]}
    cart = request.session.get("cart", {})
    cart_count = 0
    if cart:
        from market.models import Listing

        pks = [int(k) for k in cart.keys() if str(k).isdigit()]
        if pks:
            cart_count = Listing.objects.filter(pk__in=pks, is_active=True, quantity_kg__gt=0).count()

    # Mandi price freshness — single cheap query, used by footer and pricing page.
    from pricing.models import MandiPrice
    latest = MandiPrice.objects.order_by("-date").values("date", "source").first()
    if latest and latest["source"] in ("data.gov.in", "agmarknet"):
        price_freshness = latest["date"]
        price_source = latest["source"]
    elif latest:
        price_freshness = latest["date"]
        price_source = "sample"
    else:
        price_freshness = None
        price_source = "none"

    return {
        "t": labels,
        "lang": lang,
        "LANGS": LANGS,
        "cart_count": cart_count,
        "price_freshness": price_freshness,
        "price_source": price_source,
    }
