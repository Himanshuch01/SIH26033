"""Django settings for Fasal Bazaar (SIH26033 farm-to-buyer marketplace)."""
import os
from datetime import time
from decimal import Decimal
from pathlib import Path

# Load .env from project root (DATA_GOV_API_KEY and other local secrets).
# python-dotenv is already installed; fall back to a tiny manual parser if not.
BASE_DIR = Path(__file__).resolve().parent.parent
_dotenv_path = BASE_DIR / ".env"
try:
    from dotenv import load_dotenv
    load_dotenv(_dotenv_path)
except ImportError:
    # Tiny fallback: read KEY=VALUE lines, skip comments and blanks
    if _dotenv_path.exists():
        for _line in _dotenv_path.read_text(encoding="utf-8").splitlines():
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _, _v = _line.partition("=")
                os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-secret-change-before-deploying")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = ["*"] if DEBUG else os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "accounts",
    "core",
    "pricing",
    "logistics",
    "market",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "fasalbazaar.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.site",  # language labels + cart count
            ],
        },
    },
]

WSGI_APPLICATION = "fasalbazaar.wsgi.application"

DATABASES = {
    "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}
}

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 6}},
]

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "market:dashboard"
LOGOUT_REDIRECT_URL = "core:home"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---- Business rules (change these in viva to show they are configurable) ----
PLATFORM_FEE_PCT = Decimal("2.0")      # % of the farmer's amount kept by the platform
RETAIL_MARKUP_PCT = Decimal("55")      # assumed mandi-chain mark-up over the mandi modal price
ROUTES = [
    ("Samrala → Ludhiana city", 1200, Decimal("3600")),
    ("Doraha → Phagwara", 1000, Decimal("3800")),
    ("Nakodar → Jalandhar", 800, Decimal("2400")),
    ("Machhiwara → Ludhiana city", 1500, Decimal("4200")),
]
SLOT_CUTOFF_TIME = time(20, 0)         # booking cutoff on the evening before dispatch_date
STALE_DAYS = 5                         # listings harvested more than this many days ago are flagged

# ---- data.gov.in Agmarknet price fetch ----
DATA_GOV_API_KEY = os.environ.get("DATA_GOV_API_KEY", "")
DATA_GOV_RESOURCE_ID = "9ef84268-d588-465a-a308-a864a43d0070"
DATA_GOV_STATE = "Punjab"
# Map Crop.name -> list of commodity names the API might use (case-insensitive).
# Run: python manage.py fetch_prices --discover   to see the actual names from the API
# and update this dict accordingly.
COMMODITY_ALIASES = {
    "Tomato":      ["Tomato", "Tamatar"],
    "Potato":      ["Potato", "Aloo"],
    "Onion":       ["Onion", "Pyaj"],
    "Cauliflower": ["Cauliflower", "Gobhi", "Phool Gobhi"],
    "Cabbage":     ["Cabbage", "Band Gobhi"],
    "Spinach":     ["Spinach", "Palak"],
    "Carrot":      ["Carrot", "Gajar"],
    "Green Peas":  ["Green Peas", "Peas", "Pea"],
    "Wheat":       ["Wheat", "Gehun"],
    "Maize":       ["Maize", "Corn", "Makka"],
    "Kinnow":      ["Kinnow", "Kinnow Mandarin", "Kinoo"],
    "Moong":       ["Moong", "Green Gram", "Moong Dal"],
}
