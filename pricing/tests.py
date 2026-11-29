"""Unit tests for the fetch_prices management command.

All HTTP calls are mocked — no real network requests are made.
"""
import json
from datetime import date
from decimal import Decimal
from io import StringIO
from unittest.mock import MagicMock, patch, call

from django.test import TestCase, override_settings

from market.models import Crop
from pricing.models import MandiPrice
from pricing.management.commands.fetch_prices import _parse_date, Command


FAKE_ALIASES = {
    "Tomato": ["Tomato", "Tamatar"],
    "Wheat":  ["Wheat", "Gehun"],
}

FAKE_SETTINGS = dict(
    DATA_GOV_API_KEY="fake-key-for-tests",
    DATA_GOV_RESOURCE_ID="9ef84268-d588-465a-a308-a864a43d0070",
    DATA_GOV_STATE="Punjab",
    COMMODITY_ALIASES=FAKE_ALIASES,
)


def _make_record(commodity="Tomato", market="Ludhiana", arrival_date="27/11/2026", modal_price="1500"):
    return {
        "commodity": commodity,
        "market": market,
        "arrival_date": arrival_date,
        "modal_price": modal_price,
        "state": "Punjab",
    }


def _mock_response(records, status_code=200):
    mock = MagicMock()
    mock.status_code = status_code
    mock.json.return_value = {"records": records}
    return mock


class ParseDateTests(TestCase):
    def test_dd_mm_yyyy(self):
        self.assertEqual(_parse_date("27/11/2026"), date(2026, 11, 27))

    def test_yyyy_mm_dd(self):
        self.assertEqual(_parse_date("2026-11-27"), date(2026, 11, 27))

    def test_dd_mm_yyyy_dashes(self):
        self.assertEqual(_parse_date("27-11-2026"), date(2026, 11, 27))

    def test_whitespace_stripped(self):
        self.assertEqual(_parse_date("  27/11/2026  "), date(2026, 11, 27))

    def test_bad_format_returns_none(self):
        self.assertIsNone(_parse_date("not-a-date"))

    def test_empty_string_returns_none(self):
        self.assertIsNone(_parse_date(""))


@override_settings(**FAKE_SETTINGS)
class FetchPricesCommandTests(TestCase):
    def setUp(self):
        self.tomato, _ = Crop.objects.get_or_create(name="Tomato")
        self.wheat, _ = Crop.objects.get_or_create(name="Wheat")

    def _call(self, args=None, **kwargs):
        """Call the management command and return (stdout, stderr)."""
        cmd = Command()
        stdout = StringIO()
        stderr = StringIO()
        cmd.stdout = stdout
        cmd.stderr = stderr
        # Provide style helpers that don't add colour codes
        cmd.style = MagicMock()
        cmd.style.SUCCESS = lambda s: s
        cmd.style.WARNING = lambda s: s
        cmd.style.ERROR = lambda s: s
        opts = {
            "days": 7,
            "dry_run": False,
            "discover": False,
            "purge_sample": False,
        }
        opts.update(kwargs)
        cmd.handle(**opts)
        return stdout.getvalue(), stderr.getvalue()

    # ------------------------------------------------------------------
    # Alias matching
    # ------------------------------------------------------------------

    @patch("pricing.management.commands.fetch_prices.requests.Session")
    def test_alias_matching_known(self, MockSession):
        """'Tamatar' (alias for Tomato) should be saved."""
        sess = MockSession.return_value
        sess.get.return_value = _mock_response([
            _make_record(commodity="Tamatar"),
        ])
        self._call()
        self.assertEqual(MandiPrice.objects.filter(crop=self.tomato, source="data.gov.in").count(), 1)

    @patch("pricing.management.commands.fetch_prices.requests.Session")
    def test_alias_matching_unknown(self, MockSession):
        """'Brinjal' has no alias — should not be saved. Command exits non-zero."""
        sess = MockSession.return_value
        sess.get.return_value = _mock_response([
            _make_record(commodity="Brinjal"),
        ])
        with self.assertRaises(SystemExit):
            self._call()
        self.assertEqual(MandiPrice.objects.filter(source="data.gov.in").count(), 0)

    # ------------------------------------------------------------------
    # Idempotency
    # ------------------------------------------------------------------

    @patch("pricing.management.commands.fetch_prices.requests.Session")
    def test_idempotency(self, MockSession):
        """Running the command twice on the same data creates only one row.
        Second call exits non-zero because saved==0 (all duplicates)."""
        sess = MockSession.return_value
        sess.get.return_value = _mock_response([_make_record()])
        self._call()
        self.assertEqual(MandiPrice.objects.filter(source="data.gov.in").count(), 1)
        # Second call: row already exists, so saved=0, command exits non-zero
        with self.assertRaises(SystemExit):
            self._call()
        # Still only one row
        self.assertEqual(MandiPrice.objects.filter(source="data.gov.in").count(), 1)

    # ------------------------------------------------------------------
    # Dry run
    # ------------------------------------------------------------------

    @patch("pricing.management.commands.fetch_prices.requests.Session")
    def test_dry_run_saves_nothing(self, MockSession):
        """--dry-run must not write any rows to the database."""
        sess = MockSession.return_value
        sess.get.return_value = _mock_response([_make_record()])
        self._call(dry_run=True)
        self.assertEqual(MandiPrice.objects.filter(source="data.gov.in").count(), 0)

    @patch("pricing.management.commands.fetch_prices.requests.Session")
    def test_dry_run_reports_would_save(self, MockSession):
        """--dry-run should still count rows in its summary output."""
        sess = MockSession.return_value
        sess.get.return_value = _mock_response([_make_record(), _make_record(commodity="Wheat")])
        stdout, _ = self._call(dry_run=True)
        self.assertIn("Would save", stdout)

    # ------------------------------------------------------------------
    # 429 retry
    # ------------------------------------------------------------------

    @patch("pricing.management.commands.fetch_prices._time.sleep")
    @patch("pricing.management.commands.fetch_prices.requests.Session")
    def test_429_retry_then_success(self, MockSession, mock_sleep):
        """429 on the first two attempts, then 200 — should save the row."""
        sess = MockSession.return_value
        resp_429 = MagicMock()
        resp_429.status_code = 429

        resp_200 = _mock_response([_make_record()])
        sess.get.side_effect = [resp_429, resp_429, resp_200]
        self._call()
        self.assertEqual(MandiPrice.objects.filter(source="data.gov.in").count(), 1)
        # Sleep was called for each 429
        self.assertEqual(mock_sleep.call_count, 2)

    # ------------------------------------------------------------------
    # Empty response exits non-zero
    # ------------------------------------------------------------------

    @patch("pricing.management.commands.fetch_prices.requests.Session")
    def test_empty_response_exits_nonzero(self, MockSession):
        """API returning 0 records should raise SystemExit(1)."""
        sess = MockSession.return_value
        sess.get.return_value = _mock_response([])
        with self.assertRaises(SystemExit) as ctx:
            self._call()
        self.assertEqual(ctx.exception.code, 1)

    # ------------------------------------------------------------------
    # Date parsing integration
    # ------------------------------------------------------------------

    @patch("pricing.management.commands.fetch_prices.requests.Session")
    def test_bad_date_skipped(self, MockSession):
        """Records with unparseable dates are skipped, not saved."""
        sess = MockSession.return_value
        sess.get.return_value = _mock_response([
            _make_record(arrival_date="NOT-A-DATE"),
            _make_record(arrival_date="27/11/2026"),
        ])
        self._call()
        self.assertEqual(MandiPrice.objects.filter(source="data.gov.in").count(), 1)

    # ------------------------------------------------------------------
    # zero/missing price skipped
    # ------------------------------------------------------------------

    @patch("pricing.management.commands.fetch_prices.requests.Session")
    def test_zero_price_skipped(self, MockSession):
        """Records with modal_price=0 are skipped; command exits non-zero (nothing saved)."""
        sess = MockSession.return_value
        sess.get.return_value = _mock_response([
            _make_record(modal_price="0"),
        ])
        with self.assertRaises(SystemExit):
            self._call()
        self.assertEqual(MandiPrice.objects.filter(source="data.gov.in").count(), 0)

    # ------------------------------------------------------------------
    # --purge-sample
    # ------------------------------------------------------------------

    @patch("pricing.management.commands.fetch_prices.requests.Session")
    def test_purge_sample(self, MockSession):
        """--purge-sample deletes source='sample' rows before fetching."""
        sess = MockSession.return_value
        sess.get.return_value = _mock_response([_make_record()])
        # Seed a sample row
        MandiPrice.objects.create(
            crop=self.tomato, market="X", date=date(2026, 1, 1),
            modal_price=Decimal("1000"), source="sample"
        )
        self.assertEqual(MandiPrice.objects.filter(source="sample").count(), 1)
        self._call(purge_sample=True)
        self.assertEqual(MandiPrice.objects.filter(source="sample").count(), 0)
        # Real row was saved
        self.assertEqual(MandiPrice.objects.filter(source="data.gov.in").count(), 1)

    # ------------------------------------------------------------------
    # Missing API key
    # ------------------------------------------------------------------

    @override_settings(DATA_GOV_API_KEY="")
    def test_missing_api_key_raises(self):
        """An empty API key should raise CommandError before any HTTP call."""
        from django.core.management.base import CommandError
        cmd = Command()
        cmd.stdout = StringIO()
        cmd.stderr = StringIO()
        cmd.style = MagicMock()
        cmd.style.SUCCESS = lambda s: s
        cmd.style.WARNING = lambda s: s
        cmd.style.ERROR = lambda s: s
        with self.assertRaises(CommandError):
            cmd.handle(days=7, dry_run=False, discover=False, purge_sample=False)
