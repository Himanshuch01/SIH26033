"""Fetch daily Punjab mandi prices from the data.gov.in Agmarknet API.

Resource ID : 9ef84268-d588-465a-a308-a864a43d0070
Endpoint    : https://api.data.gov.in/resource/<id>?api-key=<key>&format=json&...
Fields used : state, market, commodity, modal_price, arrival_date (DD/MM/YYYY)

Usage
-----
    python manage.py fetch_prices                 # last 7 days, live save
    python manage.py fetch_prices --days 14       # last N days
    python manage.py fetch_prices --dry-run       # parse & report, do not write
    python manage.py fetch_prices --discover      # list all commodities / markets seen
    python manage.py fetch_prices --purge-sample  # delete source="sample" rows first
"""
import sys
import time as _time
from datetime import datetime
from decimal import Decimal, InvalidOperation

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from market.models import Crop
from pricing.models import MandiPrice

RESOURCE_ID = getattr(settings, "DATA_GOV_RESOURCE_ID", "9ef84268-d588-465a-a308-a864a43d0070")
API_BASE = f"https://api.data.gov.in/resource/{RESOURCE_ID}"
PAGE_LIMIT = 100
MAX_PAGES = 20
RETRY_DELAYS = (0.5, 1.0, 2.0)  # seconds between retries


def _parse_date(value: str):
    """Return a date object from various formats, or None."""
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            continue
    return None


def _get_page(session, api_key, state, offset, timeout=20):
    """Fetch one page (with up to 3 retries) and return the parsed JSON dict.

    Raises CommandError for fatal errors (401, 403).
    Returns None for 429 (after retries exhausted).
    """
    params = {
        "api-key": api_key,
        "format": "json",
        "limit": PAGE_LIMIT,
        "offset": offset,
        "filters[state.keyword]": state,
    }
    for attempt, delay in enumerate((*RETRY_DELAYS, None), start=1):
        try:
            resp = session.get(API_BASE, params=params, timeout=timeout)
        except requests.exceptions.RequestException as exc:
            if delay is None:
                raise CommandError(f"Network error after {attempt - 1} retries: {exc}") from exc
            _time.sleep(delay)
            continue

        if resp.status_code == 200:
            try:
                return resp.json()
            except ValueError as exc:
                raise CommandError(f"Invalid JSON from API: {exc}") from exc

        if resp.status_code in (401, 403):
            raise CommandError(
                f"HTTP {resp.status_code}: API key rejected. "
                "Check DATA_GOV_API_KEY and that the resource is accessible."
            )
        if resp.status_code == 429:
            if delay is None:
                return None  # give up — caller will report
            self_msg = f"HTTP 429 (rate-limited). Waiting {delay:.0f}s before retry {attempt}…"
            _time.sleep(delay)
            continue

        raise CommandError(f"Unexpected HTTP {resp.status_code} from data.gov.in.")

    return None  # all retries exhausted (429)


class Command(BaseCommand):
    help = "Fetch daily Punjab mandi modal prices from data.gov.in"

    def add_arguments(self, parser):
        parser.add_argument(
            "--days", type=int, default=7,
            help="Fetch arrival dates within the last N days (default: 7).",
        )
        parser.add_argument(
            "--dry-run", action="store_true",
            help="Parse and report without writing to the database.",
        )
        parser.add_argument(
            "--discover", action="store_true",
            help="List all commodities and markets seen; do not save anything.",
        )
        parser.add_argument(
            "--purge-sample", action="store_true",
            help="Delete all MandiPrice rows with source='sample' before fetching.",
        )

    def handle(self, *args, **opts):
        api_key = getattr(settings, "DATA_GOV_API_KEY", "") or ""
        api_key = api_key.strip()
        if not api_key:
            raise CommandError(
                "DATA_GOV_API_KEY is not set.\n"
                "Set it in your .env file (project root) or as a system environment variable."
            )

        state = getattr(settings, "DATA_GOV_STATE", "Punjab")
        aliases: dict = getattr(settings, "COMMODITY_ALIASES", {})
        dry_run = opts["dry_run"]
        discover = opts["discover"]

        # Build reverse lookup: api_commodity_name_lower -> Crop
        crop_by_alias: dict[str, "Crop"] = {}
        for crop_name, api_names in aliases.items():
            try:
                crop_obj = Crop.objects.get(name=crop_name)
            except Crop.DoesNotExist:
                self.stderr.write(self.style.WARNING(
                    f"COMMODITY_ALIASES: Crop '{crop_name}' not found in database — skipping."
                ))
                continue
            for api_name in api_names:
                crop_by_alias[api_name.lower()] = crop_obj

        if not discover and not crop_by_alias:
            self.stderr.write(self.style.WARNING(
                "COMMODITY_ALIASES is empty or no matching Crops found. "
                "Nothing will be saved. Run --discover to see commodity names."
            ))

        # --purge-sample
        if opts["purge_sample"] and not dry_run:
            deleted, _ = MandiPrice.objects.filter(source="sample").delete()
            self.stdout.write(self.style.WARNING(f"Purged {deleted} sample MandiPrice rows."))

        # --- paginated fetch ---
        session = requests.Session()
        session.headers["Accept"] = "application/json"

        all_records = []
        pages = 0
        self.stdout.write(f"Fetching {state} mandi prices (up to {MAX_PAGES} pages)…")

        for page_num in range(MAX_PAGES):
            offset = page_num * PAGE_LIMIT
            payload = _get_page(session, api_key, state, offset)
            if payload is None:
                self.stderr.write(self.style.ERROR("Rate-limit retries exhausted. Stopping."))
                break

            records = payload.get("records", [])
            pages += 1
            all_records.extend(records)

            if len(records) < PAGE_LIMIT:
                break  # last page

        total_rows = len(all_records)
        self.stdout.write(f"Fetched {total_rows} rows across {pages} page(s).")

        # --- discover mode ---
        if discover:
            commodities: dict[str, int] = {}
            markets: set[str] = set()
            for rec in all_records:
                c = (rec.get("commodity") or "").strip()
                m = (rec.get("market") or "").strip()
                if c:
                    commodities[c] = commodities.get(c, 0) + 1
                if m:
                    markets.add(m)
            self.stdout.write("\n=== Commodities seen ===")
            for name, cnt in sorted(commodities.items()):
                matched = "✓ " + next(
                    (k for k, aliases_list in aliases.items()
                     if name.lower() in [a.lower() for a in aliases_list]), ""
                ) if any(name.lower() in [a.lower() for a in v] for v in aliases.values()) else "✗ no alias"
                self.stdout.write(f"  {name!r:40s} {cnt:5d} rows   {matched}")
            self.stdout.write(f"\n=== Markets seen ({len(markets)}) ===")
            for mkt in sorted(markets):
                self.stdout.write(f"  {mkt}")
            return

        # --- process and save ---
        saved = 0
        skipped_dup = 0
        skipped_unknown: set[str] = set()
        skipped_bad = 0
        newest_date = None

        for rec in all_records:
            commodity = (rec.get("commodity") or "").strip()
            crop = crop_by_alias.get(commodity.lower())
            if crop is None:
                if commodity:
                    skipped_unknown.add(commodity)
                continue

            market_name = (rec.get("market") or "").strip()
            if not market_name:
                skipped_bad += 1
                continue

            arrival_str = (rec.get("arrival_date") or "").strip()
            dt = _parse_date(arrival_str) if arrival_str else None
            if dt is None:
                skipped_bad += 1
                continue

            try:
                modal_price = Decimal(str(rec.get("modal_price", "") or "").strip())
                if modal_price <= 0:
                    raise ValueError("non-positive")
            except (InvalidOperation, ValueError):
                skipped_bad += 1
                continue

            if newest_date is None or dt > newest_date:
                newest_date = dt

            if dry_run:
                saved += 1  # count what would be saved
                continue

            _, created = MandiPrice.objects.get_or_create(
                crop=crop,
                market=market_name,
                date=dt,
                source="data.gov.in",
                defaults={"modal_price": modal_price},
            )
            if created:
                saved += 1
            else:
                skipped_dup += 1

        # --- summary ---
        self.stdout.write("\n" + "=" * 50)
        prefix = "[DRY RUN] " if dry_run else ""
        self.stdout.write(self.style.SUCCESS(
            f"{prefix}Pages: {pages}  |  Rows: {total_rows}  |  "
            f"{'Would save' if dry_run else 'Saved'}: {saved}  |  "
            f"Duplicates skipped: {skipped_dup}  |  "
            f"Bad/unparseable: {skipped_bad}  |  "
            f"Unknown commodity: {len(skipped_unknown)}"
        ))
        if newest_date:
            self.stdout.write(f"Newest arrival_date in this batch: {newest_date}")
        if skipped_unknown:
            self.stdout.write(f"Unknown commodities: {', '.join(sorted(skipped_unknown))}")

        if not dry_run and saved == 0 and total_rows > 0:
            self.stderr.write(self.style.ERROR(
                "No rows were saved. Check COMMODITY_ALIASES in settings.py. "
                "Run --discover to see what the API returns."
            ))
            sys.exit(1)

        if total_rows == 0:
            self.stderr.write(self.style.ERROR(
                "API returned 0 records. Check your API key, the resource ID, and the state filter."
            ))
            sys.exit(1)
