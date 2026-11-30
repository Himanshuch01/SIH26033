def dispatch_slot(slot):
    """Locks logistics cost per kg on all non-cancelled orders and marks slot dispatched."""
    from market.models import Activity, Order

    per_kg = slot.cost_per_kg()
    Order.objects.filter(slot=slot).exclude(status="cancelled").update(
        logistics_per_kg_locked=per_kg, status="dispatched"
    )
    slot.status = "dispatched"
    slot.save(update_fields=["status"])
    Activity.objects.create(
        kind="truck_dispatched",
        text=f"Truck {slot.route} ({slot.dispatch_date:%d %b}) dispatched at ₹{per_kg:.2f}/kg.",
    )
    return per_kg
