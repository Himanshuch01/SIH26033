# Fasal Bazaar (फ़सल बाज़ार)

A Django marketplace for **SIH26033**: farmers and FPOs sell directly to consumers and bulk buyers,
with explainable price forecasting, transparent quality grading, and pooled (shared-truck) logistics.

## Run it (5 commands)

```bash
python -m venv venv
venv\Scripts\activate          # Windows   (Mac/Linux: source venv/bin/activate)
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo     # demo users, crops, prices, listings, trucks, orders
python manage.py runserver
```

Open http://127.0.0.1:8000. Demo logins (password `demo123`):
farmers `gurpreet`, `harjinder`, `balwinder`, `jaswant`, `manpreet`, `sukhdev`;
buyers `sai_mess`, `langar_seva`, `rasoi`, `greenbasket`.
Admin: `python manage.py createsuperuser`, then /admin/.
Run tests: `python manage.py test`.

## What is unique

| Feature | Where | How it works |
|---|---|---|
| "Where did your rupee go?" | `market/services.py`, `market/_split.html` | Splits every basket into farmer share, platform fee and shared-truck cost, and compares with the typical mandi chain. |
| Shared-truck logistics | `logistics/models.py` | A truck has a fixed trip cost. Cost/kg = trip cost / booked kg, so it falls as the truck fills. A live HTMX meter shows your order's effect before you pay. |
| Requirement board | `market/models.py` (Requirement, Bid) | A mess posts "200 kg tomatoes a week". Several farmers bid and the buyer accepts bids until it is filled. |
| Explainable forecast | `pricing/services.py` | Weekly average, 4/12-week moving averages and a monthly seasonal index. Gives Hold / Sell now / Steady with the reasons in plain words. |
| Transparent grading | `market/models.py` | Three checks scored 1-3 give grade A/B/C. Grade sets the fair price band (A = mandi +10%, B = mandi, C = mandi -12%). |
| EN / हिं / ਪੰਜਾਬੀ toggle | `core/i18n.py` | Label dictionary in the session, plus Hindi and Punjabi crop names. |

## Real data

The seeded mandi prices are **sample data** (seasonal pattern + noise) so the forecast has history.
To use real Agmarknet / data.gov.in prices:
`python manage.py import_prices prices.csv` with columns `commodity, market, date, modal_price` (₹/quintal).
The 55% mandi-chain mark-up in `settings.py` (`RETAIL_MARKUP_PCT`) is an **assumption** you can change and justify in the viva.
To seed the demo without generating sample prices (e.g. after running `fetch_prices`):
`python manage.py seed_demo --no-prices`

## Running it daily

Two management commands keep prices and truck slots current:

- `python manage.py fetch_prices` — fetches Punjab mandi modal prices from data.gov.in using `DATA_GOV_API_KEY`
- `python manage.py create_daily_slots` — creates tomorrow's delivery slots for all `ROUTES` in `settings.py`

Options for `fetch_prices`:

| Flag | Effect |
|---|---|
| `--days N` | Fetch last N days of arrival dates (default 7) |
| `--dry-run` | Parse and report without writing to DB |
| `--discover` | List all commodity / market names the API returns, with alias match status |
| `--purge-sample` | Delete `source="sample"` rows before fetching real data |

### Setup: API key

1. Copy `.env.example` to `.env` in the project root.
2. Fill in your free [data.gov.in](https://data.gov.in) API key: `DATA_GOV_API_KEY=abc123…`
3. `.env` is listed in `.gitignore` — it will never be committed.

Run once to verify aliases before scheduling:

```bash
python manage.py fetch_prices --discover
python manage.py fetch_prices --dry-run
```

### Windows Task Scheduler (recommended)

Use the included batch script — it activates the venv and appends a timestamped log:

```
scripts\run_daily_fetch.bat
```

Schedule it via Task Scheduler UI:
1. Open **Task Scheduler → Create Basic Task**
2. Name: `FasalBazaar_FetchPrices`
3. Trigger: **Daily**, 06:00
4. Action: **Start a program** → `D:\khetkhata\khetkhata\scripts\run_daily_fetch.bat`
5. Start In: `D:\khetkhata\khetkhata`
6. Set `DATA_GOV_API_KEY` in **System Environment Variables** (Control Panel → Advanced System Settings → Environment Variables) — **not** in the `.bat` file.

Or via command-line (Administrator PowerShell):

```bat
schtasks /Create /TN "FasalBazaar_FetchPrices" /TR "D:\khetkhata\khetkhata\scripts\run_daily_fetch.bat" /SC DAILY /ST 06:00 /F
schtasks /Create /TN "FasalBazaar_DailySlots"  /TR "cmd /c cd /d D:\khetkhata\khetkhata && python manage.py create_daily_slots" /SC DAILY /ST 06:05 /F
```

### Linux / macOS (`cron`)

```cron
0 6 * * * cd /path/to/fasalbazaar && DATA_GOV_API_KEY=your_key /path/to/venv/bin/python manage.py fetch_prices >> /var/log/fasalbazaar_prices.log 2>&1
5 6 * * * cd /path/to/fasalbazaar && /path/to/venv/bin/python manage.py create_daily_slots >> /var/log/fasalbazaar_slots.log 2>&1
```

## Django concepts covered (for the CA / viva)

- **Project structure:** 5 apps (`accounts`, `core`, `market`, `logistics`, `pricing`), settings, URL includes with namespaces
- **Models and ORM:** ForeignKey, unique_together, indexes, TextChoices, `aggregate(Sum)`, `annotate(Count)`, `select_related`, `prefetch_related`, `Q` objects, `select_for_update`
- **Custom user model:** `AbstractUser` with a `role` field (farmer / buyer)
- **Authentication and authorisation:** `LoginView`, `LogoutView`, `@login_required`, a custom `role_required` decorator, ownership checks
- **Forms:** `ModelForm`, `UserCreationForm`, custom `clean()` and `clean_<field>()` validation, widgets, `ModelChoiceField`
- **Views:** function-based and class-based (`ListView`, `DetailView`), POST-redirect-GET, `require_POST`, `transaction.atomic`
- **Sessions:** cart in `request.session` (`market/cart.py`), language choice
- **Templates:** inheritance, includes, custom filters and tags (`core/templatetags/ledger.py`), context processor
- **Static and media files:** CSS, vendored HTMX, ImageField uploads
- **Admin:** customised `ModelAdmin`, inlines, custom action (dispatch a truck)
- **Management commands:** `seed_demo`, `import_prices`
- **Messages framework, pagination, testing** (`market/tests.py`, 12 tests)

## Folder map

```
accounts/   custom User, register
core/       home, language toggle, template tags, context processor
market/     crops, listings, cart, orders, requirements, bids, dashboards
logistics/  delivery slots (shared trucks) and the live meter
pricing/    mandi prices, forecast, price hint
templates/  one folder per app    static/  css + htmx
```

Ideas to extend: payment gateway (Razorpay test mode), SMS alerts, FPO sub-accounts, real photo uploads from the farmer's phone.
