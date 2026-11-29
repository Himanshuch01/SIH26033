"""Create tomorrow's DeliverySlot for each configured route if it does not already exist."""
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from logistics.models import DeliverySlot


class Command(BaseCommand):
    help = "Create tomorrow's DeliverySlot for each route in settings.ROUTES"

    def handle(self, *args, **opts):
        tomorrow = timezone.localdate() + timedelta(days=1)
        created_count = 0
        for route, cap, cost in getattr(settings, "ROUTES", []):
            _, created = DeliverySlot.objects.get_or_create(
                route=route,
                dispatch_date=tomorrow,
                defaults={"capacity_kg": cap, "vehicle_cost": cost, "status": "open"},
            )
            if created:
                created_count += 1
        self.stdout.write(self.style.SUCCESS(
            f"create_daily_slots: {created_count} created for {tomorrow}."
        ))
