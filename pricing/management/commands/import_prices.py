"""Import real Agmarknet / data.gov.in price rows from CSV.

Supports two CSV formats:
1. Flat CSV (header names matched case-insensitively):
       commodity, market, date (YYYY-MM-DD or DD/MM/YYYY), modal_price
2. Agmarknet "Marketwise Price & Arrival Report" pivot CSV:
       Commodity Group, Commodity, MSP ..., "Price on 27 Nov, 2026", ...

Usage:
    python manage.py import_prices prices.csv
    python manage.py import_prices prices.csv --purge-sample
"""
import csv
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from market.models import Crop
from pricing.models import MandiPrice

_PRICE_COL_RE = re.compile(r"^price\s+on\s+(.+)$", re.IGNORECASE)


def parse_date(s):
    s = s.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b, %Y", "%d %B, %Y", "%d %b %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(s)


def _crop_lookup():
    """Map lowercase commodity names and COMMODITY_ALIASES to Crop objects."""
    crops = {c.name.lower(): c for c in Crop.objects.all()}
    for crop_name, aliases in getattr(settings, "COMMODITY_ALIASES", {}).items():
        crop = crops.get(crop_name.lower())
        if crop:
            for alias in aliases:
                crops.setdefault(alias.lower(), crop)
    return crops


class Command(BaseCommand):
    help = "Import daily mandi modal prices from a flat or Agmarknet report CSV file"

    def add_arguments(self, parser):
        parser.add_argument("csv_file")
        parser.add_argument("--source", default="agmarknet")
        parser.add_argument("--market", default="Agmarknet (All)")
        parser.add_argument(
            "--purge-sample",
            action="store_true",
            help="Delete all MandiPrice rows with source='sample' before importing.",
        )

    def handle(self, *args, **opts):
        crops = _crop_lookup()
        try:
            fh = open(opts["csv_file"], newline="", encoding="utf-8-sig")
        except OSError as e:
            raise CommandError(e)

        with fh:
            rows = list(csv.reader(fh))

        if not rows:
            raise CommandError("CSV file is empty.")

        # Find header row (handles Agmarknet report files with leading title rows)
        header_idx = None
        for idx, r in enumerate(rows[:10]):
            lowered = [c.strip().lower() for c in r]
            if "commodity" in lowered:
                header_idx = idx
                break
        if header_idx is None:
            raise CommandError("Could not find a 'Commodity' header row in CSV.")

        if opts["purge_sample"]:
            deleted, _ = MandiPrice.objects.filter(source="sample").delete()
            self.stdout.write(self.style.WARNING(f"Purged {deleted} sample MandiPrice rows."))

        headers = [c.strip() for c in rows[header_idx]]
        lower_headers = [h.lower() for h in headers]
        price_cols = []
        for i, h in enumerate(headers):
            m = _PRICE_COL_RE.match(h)
            if m:
                price_cols.append((i, parse_date(m.group(1))))

        made, updated, skipped = 0, 0, set()
        source = opts["source"]

        for raw in rows[header_idx + 1:]:
            if not any(cell.strip() for cell in raw):
                continue
            if price_cols:
                # Agmarknet pivot report format
                row_map = dict(zip(lower_headers, raw))
                comm_name = (row_map.get("commodity") or "").strip()
                crop = crops.get(comm_name.lower())
                if not crop:
                    if comm_name:
                        skipped.add(comm_name)
                    continue
                market_name = (row_map.get("market") or opts["market"]).strip()
                for col_idx, dt in price_cols:
                    if col_idx >= len(raw):
                        continue
                    val = raw[col_idx].strip()
                    if not val or val == "-":
                        continue
                    try:
                        price = Decimal(val.replace(",", ""))
                    except InvalidOperation:
                        continue
                    _, created = MandiPrice.objects.update_or_create(
                        crop=crop,
                        market=market_name,
                        date=dt,
                        source=source,
                        defaults={"modal_price": price},
                    )
                    if created:
                        made += 1
                    else:
                        updated += 1
            else:
                # Standard flat CSV format
                row = {k.lower(): (v or "").strip() for k, v in zip(headers, raw)}
                comm_name = row.get("commodity", "")
                crop = crops.get(comm_name.lower())
                if not crop:
                    if comm_name:
                        skipped.add(comm_name)
                    continue
                try:
                    _, created = MandiPrice.objects.update_or_create(
                        crop=crop,
                        market=row.get("market") or opts["market"],
                        date=parse_date(row["date"]),
                        source=source,
                        defaults={"modal_price": Decimal(row["modal_price"].replace(",", ""))},
                    )
                    if created:
                        made += 1
                    else:
                        updated += 1
                except (KeyError, ValueError, InvalidOperation):
                    continue

        self.stdout.write(self.style.SUCCESS(f"Imported {made} new rows, updated {updated} rows."))
        if skipped:
            self.stdout.write(f"Skipped unknown commodities: {', '.join(sorted(skipped))}")
