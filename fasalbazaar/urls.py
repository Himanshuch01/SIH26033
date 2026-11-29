from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from market import views as market_views

admin.site.site_header = "Fasal Bazaar admin"
admin.site.site_title = "Fasal Bazaar"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("accounts.urls")),
    path("market/", include("market.urls")),
    path("trucks/", include("logistics.urls")),
    path("prices/", include("pricing.urls")),
    path("desk/today/", market_views.desk_today, name="desk_today"),
    path("", include("core.urls")),
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
