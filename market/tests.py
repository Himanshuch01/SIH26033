from datetime import timedelta
from decimal import Decimal

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from logistics.models import DeliverySlot
from market.models import Activity, Bid, Listing, Order, OrderItem, Requirement, grade_from_scores
from market.services import split
from pricing import services as price_services


class GradeAndMoneyTests(TestCase):
    def test_grade_rubric(self):
        self.assertEqual(grade_from_scores(3, 3, 2), "A")
        self.assertEqual(grade_from_scores(2, 2, 2), "B")
        self.assertEqual(grade_from_scores(1, 2, 1), "C")

    def test_split_adds_up(self):
        s = split(Decimal("1000"), 50, Decimal("4.00"), Decimal("1800"))
        self.assertEqual(s["fee"], Decimal("20.00"))
        self.assertEqual(s["total"], Decimal("1220.00"))
        self.assertEqual(s["saving"], Decimal("580.00"))

    def test_truck_cost_falls_as_it_fills(self):
        slot = DeliverySlot(route="A to B", dispatch_date="2030-01-01", capacity_kg=1000, vehicle_cost=3000, min_fill_pct=30)
        self.assertEqual(slot.cost_per_kg(0), Decimal("10.00"))   # floor at 30% -> 3000/300
        self.assertEqual(slot.cost_per_kg(1000), Decimal("3.00"))  # full truck


class FlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    def test_public_pages(self):
        for name in ["core:home", "market:listing_list", "market:requirement_list", "logistics:board",
                     "pricing:insights", "accounts:login", "accounts:register"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        l = Listing.objects.first()
        self.assertEqual(self.client.get(l.get_absolute_url()).status_code, 200)
        r = Requirement.objects.first()
        self.assertEqual(self.client.get(r.get_absolute_url()).status_code, 200)

    def test_language_toggle(self):
        self.client.get(reverse("core:set_lang", args=["hi"]))
        self.assertIn("खेत से घर तक", self.client.get(reverse("core:home")).content.decode())

    def test_forecast(self):
        crop = Listing.objects.first().crop
        fc = price_services.forecast(crop.pk)
        self.assertIn(fc["advice"], {"hold", "sell", "steady"})
        self.assertEqual(len(fc["forecast"]), 6)

    def test_buyer_can_order_and_stock_drops(self):
        self.client.login(username="greenbasket", password="demo123")
        l = Listing.objects.filter(farmer__username="gurpreet", crop__name="Tomato").first()
        before = l.quantity_kg
        self.assertEqual(self.client.post(reverse("market:cart_add", args=[l.pk]), {"qty": "20"}).status_code, 302)
        slot = DeliverySlot.objects.open_slots().first()
        resp = self.client.post(reverse("market:checkout"), {"slot": slot.pk, "address": "Ludhiana", "note": ""})
        self.assertEqual(resp.status_code, 302)
        order = Order.objects.filter(buyer__username="greenbasket").latest("pk")
        l.refresh_from_db()
        self.assertEqual(l.quantity_kg, before - 20)
        self.assertEqual(self.client.get(order.get_absolute_url()).status_code, 200)
        # cancel restores stock
        self.client.post(reverse("market:order_cancel", args=[order.pk]))
        l.refresh_from_db()
        self.assertEqual(l.quantity_kg, before)

    def test_min_order_enforced(self):
        self.client.login(username="rasoi", password="demo123")
        l = Listing.objects.first()
        self.client.post(reverse("market:cart_add", args=[l.pk]), {"qty": "1"})
        self.assertNotIn(str(l.pk), self.client.session.get("cart", {}))

    def test_farmer_cannot_buy_and_dashboards_render(self):
        self.client.login(username="gurpreet", password="demo123")
        l = Listing.objects.first()
        self.client.post(reverse("market:cart_add", args=[l.pk]), {"qty": "20"})
        self.assertFalse(self.client.session.get("cart"))
        for name in ["market:dashboard", "market:order_list"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.client.logout()
        self.client.login(username="rasoi", password="demo123")
        for name in ["market:dashboard", "market:order_list", "market:cart"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        o = Order.objects.filter(buyer__username="rasoi").first()
        self.assertEqual(self.client.get(o.get_absolute_url()).status_code, 200)

    def test_bid_and_accept(self):
        r = Requirement.objects.get(crop__name="Spinach")
        r.min_grade = "B"
        r.save()
        self.client.login(username="harjinder", password="demo123")
        l = Listing.objects.get(farmer__username="harjinder", crop__name="Spinach")
        resp = self.client.post(r.get_absolute_url(), {"listing": l.pk, "quantity_kg_per_week": "60", "price_per_kg": "28", "note": ""})
        self.assertEqual(resp.status_code, 302)
        bid = r.bids.get()
        self.client.logout()
        self.client.login(username="rasoi", password="demo123")
        self.client.post(reverse("market:bid_decide", args=[bid.pk, "accept"]))
        r.refresh_from_db()
        self.assertEqual(r.status, "filled")

    def test_cart_badge_only_active_in_stock(self):
        self.client.login(username="rasoi", password="demo123")
        resp = self.client.get(reverse("core:home"))
        self.assertEqual(resp.context["cart_count"], 0)

        l = Listing.objects.filter(quantity_kg__gt=10, is_active=True).first()
        self.client.post(reverse("market:cart_add", args=[l.pk]), {"qty": "5"})
        resp = self.client.get(reverse("core:home"))
        self.assertEqual(resp.context["cart_count"], 1)

        l.is_active = False
        l.save(update_fields=["is_active"])
        resp = self.client.get(reverse("core:home"))
        self.assertEqual(resp.context["cart_count"], 0)

        l.is_active = True
        l.quantity_kg = 0
        l.save(update_fields=["is_active", "quantity_kg"])
        resp = self.client.get(reverse("core:home"))
        self.assertEqual(resp.context["cart_count"], 0)

    def test_order_lifecycle_and_permissions(self):
        slot = DeliverySlot.objects.open_slots().first()
        self.client.login(username="gurpreet", password="demo123")
        resp = self.client.post(reverse("logistics:dispatch", args=[slot.pk]))
        slot.refresh_from_db()
        self.assertEqual(slot.status, "open")

        admin_user = User.objects.create_superuser(username="adminuser", password="adminpassword", email="admin@example.com")
        self.client.login(username="adminuser", password="adminpassword")
        resp = self.client.post(reverse("logistics:dispatch", args=[slot.pk]))
        self.assertEqual(resp.status_code, 302)
        slot.refresh_from_db()
        self.assertEqual(slot.status, "dispatched")

        order = Order.objects.filter(slot=slot).exclude(status="cancelled").first()
        if not order:
            buyer = User.objects.get(username="rasoi")
            order = Order.objects.create(buyer=buyer, slot=slot, address="Test address", status="dispatched")
        else:
            self.assertEqual(order.status, "dispatched")

        # Another buyer cannot mark delivered
        self.client.login(username="greenbasket", password="demo123")
        resp = self.client.post(reverse("market:order_delivered", args=[order.pk]))
        self.assertEqual(resp.status_code, 404)
        order.refresh_from_db()
        self.assertNotEqual(order.status, "delivered")

        # Owner buyer can confirm delivery
        self.client.login(username=order.buyer.username, password="demo123")
        resp = self.client.post(reverse("market:order_delivered", args=[order.pk]))
        self.assertEqual(resp.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.status, "delivered")

    def test_bid_withdrawal_and_permissions(self):
        r = Requirement.objects.get(crop__name="Wheat")
        r.status = "open"
        r.save()
        farmer = User.objects.get(username="harjinder")
        r.bids.filter(farmer=farmer).delete()

        bid = Bid.objects.create(requirement=r, farmer=farmer, quantity_kg_per_week=50, price_per_kg=25, status="pending")

        # Another farmer cannot withdraw
        self.client.login(username="gurpreet", password="demo123")
        resp = self.client.post(reverse("market:bid_withdraw", args=[bid.pk]))
        self.assertEqual(resp.status_code, 404)
        self.assertTrue(Bid.objects.filter(pk=bid.pk).exists())

        # Cannot withdraw accepted bid
        bid.status = "accepted"
        bid.save(update_fields=["status"])
        self.client.login(username="harjinder", password="demo123")
        resp = self.client.post(reverse("market:bid_withdraw", args=[bid.pk]))
        self.assertTrue(Bid.objects.filter(pk=bid.pk).exists())

        # Can withdraw pending bid
        bid.status = "pending"
        bid.save(update_fields=["status"])
        resp = self.client.post(reverse("market:bid_withdraw", args=[bid.pk]))
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(Bid.objects.filter(pk=bid.pk).exists())

        # Farmer can bid again after withdrawal
        resp = self.client.get(r.get_absolute_url())
        self.assertContains(resp, "Submit bid")

    def test_requirement_min_grade_enforcement(self):
        from market.forms import BidForm
        r = Requirement.objects.get(crop__name="Spinach")
        r.min_grade = "A"
        r.save()
        harjinder = User.objects.get(username="harjinder")
        l = Listing.objects.get(farmer=harjinder, crop__name="Spinach")
        self.assertEqual(l.grade, "B")

        form = BidForm(requirement=r, farmer=harjinder)
        self.assertNotIn(l, form.fields["listing"].queryset)
        self.assertIn("You have no active Grade A or better listings", form.fields["listing"].help_text)

        invalid_form = BidForm({"listing": l.pk, "quantity_kg_per_week": "50", "price_per_kg": "28"}, requirement=r, farmer=harjinder)
        self.assertFalse(invalid_form.is_valid())

        r.min_grade = "B"
        r.save()
        form_b = BidForm(requirement=r, farmer=harjinder)
        self.assertIn(l, form_b.fields["listing"].queryset)

    def test_home_page_no_negative_savings(self):
        resp = self.client.get(reverse("core:home"))
        self.assertEqual(resp.status_code, 200)
        content = resp.content.decode("utf-8")
        self.assertNotIn("-₹", content)
        self.assertNotIn("(-", content)

    def test_htmx_fragments(self):
        slot = DeliverySlot.objects.open_slots().first()
        self.assertContains(self.client.get(reverse("logistics:preview"), {"slot": slot.pk, "kg": "100"}), "per kg" if False else "Delivery is")
        self.assertEqual(self.client.get(reverse("pricing:hint"), {"crop": Listing.objects.first().crop_id}).status_code, 200)
        self.assertEqual(self.client.get(reverse("logistics:meter", args=[slot.pk])).status_code, 200)

    def test_activity_feed_created_and_polled(self):
        Activity.objects.all().delete()
        # 1. Order placed & cancelled
        self.client.login(username="greenbasket", password="demo123")
        l = Listing.objects.filter(farmer__username="gurpreet", crop__name="Tomato").first()
        self.client.post(reverse("market:cart_add", args=[l.pk]), {"qty": "15"})
        slot = DeliverySlot.objects.open_slots().first()
        self.client.post(reverse("market:checkout"), {"slot": slot.pk, "address": "Secret Street 99", "note": ""})
        order = Order.objects.filter(buyer__username="greenbasket").latest("pk")
        self.assertTrue(Activity.objects.filter(kind="order_placed").exists())
        placed_text = Activity.objects.filter(kind="order_placed").first().text
        self.assertNotIn("Secret Street 99", placed_text)

        self.client.post(reverse("market:order_cancel", args=[order.pk]))
        self.assertTrue(Activity.objects.filter(kind="order_cancelled").exists())

        # 2. Bid placed & accepted
        r = Requirement.objects.get(crop__name="Spinach")
        r.min_grade = "B"
        r.save()
        self.client.login(username="harjinder", password="demo123")
        l_spin = Listing.objects.get(farmer__username="harjinder", crop__name="Spinach")
        self.client.post(r.get_absolute_url(), {"listing": l_spin.pk, "quantity_kg_per_week": "60", "price_per_kg": "28", "note": ""})
        bid = r.bids.get()
        self.assertTrue(Activity.objects.filter(kind="bid_placed").exists())

        self.client.login(username="rasoi", password="demo123")
        self.client.post(reverse("market:bid_decide", args=[bid.pk, "accept"]))
        self.assertTrue(Activity.objects.filter(kind="bid_accepted").exists())

        # 3. Live polling endpoint & home page panel
        resp = self.client.get(reverse("core:activity_fragment"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'hx-trigger="every 5s"')
        home_resp = self.client.get(reverse("core:home"))
        self.assertContains(home_resp, "Live activity")

    def test_slot_cutoff_refuses_past_cutoff_checkout(self):
        today = timezone.localdate()
        past_cutoff_slot = DeliverySlot.objects.create(
            route="Cutoff Test Route", dispatch_date=today, capacity_kg=1000, vehicle_cost=3000, status="open"
        )
        self.assertTrue(past_cutoff_slot.is_past_cutoff)

        self.client.login(username="greenbasket", password="demo123")
        l = Listing.objects.filter(quantity_kg__gt=20, is_active=True).first()
        self.client.post(reverse("market:cart_add", args=[l.pk]), {"qty": "10"})
        before_orders = Order.objects.count()
        resp = self.client.post(reverse("market:checkout"), {
            "slot": past_cutoff_slot.pk, "address": "Ludhiana", "note": ""
        })
        self.assertEqual(resp.status_code, 200)  # re-renders checkout form with validation error
        self.assertEqual(Order.objects.count(), before_orders)

    def test_farmer_live_orders_panel_isolation(self):
        # Create an order containing ONLY balwinder's listing
        balwinder_listing = Listing.objects.filter(farmer__username="balwinder", quantity_kg__gt=20).first()
        slot = DeliverySlot.objects.open_slots().first()
        buyer = User.objects.get(username="rasoi")
        isolated_order = Order.objects.create(buyer=buyer, slot=slot, address="Test addr", status="placed")
        OrderItem.objects.create(
            order=isolated_order, listing=balwinder_listing,
            quantity_kg=Decimal("10"), price_per_kg=balwinder_listing.price_per_kg, grade=balwinder_listing.grade
        )

        # Gurpreet fetches their live orders fragment -> must NOT see isolated_order
        self.client.login(username="gurpreet", password="demo123")
        resp = self.client.get(reverse("market:farmer_orders_fragment"))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, f"#{isolated_order.pk}")

        # Non-farmer cannot access farmer_orders_fragment
        self.client.login(username="rasoi", password="demo123")
        resp_buyer = self.client.get(reverse("market:farmer_orders_fragment"))
        self.assertEqual(resp_buyer.status_code, 302)

    def test_stale_days_and_desk_today_and_daily_slots(self):
        # Stale listing flag
        old_listing = Listing.objects.filter(is_active=True).first()
        old_listing.harvest_date = timezone.localdate() - timedelta(days=10)
        old_listing.save(update_fields=["harvest_date"])
        self.assertTrue(old_listing.is_stale)
        self.assertContains(self.client.get(old_listing.get_absolute_url()), "Older stock")

        # create_daily_slots idempotency
        call_command("create_daily_slots", verbosity=0)
        count_after_first = DeliverySlot.objects.count()
        call_command("create_daily_slots", verbosity=0)
        self.assertEqual(DeliverySlot.objects.count(), count_after_first)

        # /desk/today/ staff-only check
        self.client.login(username="gurpreet", password="demo123")
        self.assertEqual(self.client.get(reverse("desk_today")).status_code, 302)
        User.objects.create_superuser("staffcheck", "s@example.com", "pass123")
        self.client.login(username="staffcheck", password="pass123")
        resp_staff = self.client.get(reverse("desk_today"))
        self.assertEqual(resp_staff.status_code, 200)
        self.assertContains(resp_staff, "Today's operations")

    def test_register_creates_farmer(self):
        resp = self.client.post(reverse("accounts:register"), {
            "username": "newfarmer", "first_name": "Test", "role": "farmer", "phone": "", "village": "X",
            "district": "Y", "org_name": "", "password1": "Str0ngPass!9", "password2": "Str0ngPass!9"})
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(User.objects.get(username="newfarmer").is_farmer)

    def test_live_polling_panels_and_e2e_flow(self):
        """End-to-end farmer/buyer flow + live 5s HTMX fragment verification."""
        Activity.objects.all().delete()
        gurpreet_listing = Listing.objects.filter(farmer__username="gurpreet", is_active=True, quantity_kg__gte=20).first()
        slot = DeliverySlot.objects.open_slots().first()
        qty_before = gurpreet_listing.quantity_kg
        filled_before = slot.filled_kg
        cost_before = slot.cost_per_kg()

        # Anonymous users cannot access authenticated live panels
        for url in [
            reverse("market:farmer_orders_fragment"),
            reverse("market:farmer_stats_fragment"),
            reverse("market:order_list_fragment"),
        ]:
            self.assertEqual(self.client.get(url).status_code, 302)

        # (a)-(b) rasoi adds gurpreet listing to cart and checks out on an open truck
        self.client.login(username="rasoi", password="demo123")
        self.client.post(reverse("market:cart_add", args=[gurpreet_listing.pk]), {"qty": "10"})
        resp = self.client.post(reverse("market:checkout"), {"slot": slot.pk, "address": "Model Town, Ludhiana", "note": ""})
        self.assertEqual(resp.status_code, 302)
        order = Order.objects.filter(buyer__username="rasoi").latest("pk")
        self.assertEqual(order.items.count(), 1)
        self.assertEqual(self.client.session.get("cart", {}), {})

        gurpreet_listing.refresh_from_db()
        self.assertEqual(gurpreet_listing.quantity_kg, qty_before - Decimal("10"))
        self.assertEqual(slot.filled_kg, filled_before + Decimal("10"))
        self.assertLessEqual(slot.cost_per_kg(), cost_before)

        # Anonymous cannot access order_status_fragment either
        self.client.logout()
        self.assertEqual(self.client.get(reverse("market:order_status_fragment", args=[order.pk])).status_code, 302)

        # Market listing rows fragment & truck meter & preview & home activity reflect updated stock/truck
        rows_resp = self.client.get(reverse("market:listing_rows_fragment"), {"crop": gurpreet_listing.crop_id})
        self.assertEqual(rows_resp.status_code, 200)
        self.assertContains(rows_resp, f"{int(gurpreet_listing.quantity_kg)} kg")
        meter_resp = self.client.get(reverse("logistics:meter", args=[slot.pk]))
        self.assertContains(meter_resp, f"{slot.filled_kg:g} kg")
        preview_resp = self.client.get(reverse("logistics:preview"), {"slot": slot.pk, "kg": "10"})
        self.assertContains(preview_resp, "every 5s")
        act_resp = self.client.get(reverse("core:activity_fragment"))
        self.assertContains(act_resp, "Rasoi")

        # (a) gurpreet's live desk panels contain the new order & updated earnings
        self.client.login(username="gurpreet", password="demo123")
        f_orders = self.client.get(reverse("market:farmer_orders_fragment"))
        self.assertContains(f_orders, f"#{order.pk}")
        f_stats = self.client.get(reverse("market:farmer_stats_fragment"))
        self.assertEqual(f_stats.status_code, 200)
        self.assertContains(f_stats, "every 5s")

        # (b) Another farmer (harjinder) does NOT see gurpreet's order
        self.client.login(username="harjinder", password="demo123")
        h_orders = self.client.get(reverse("market:farmer_orders_fragment"))
        self.assertNotContains(h_orders, f"#{order.pk}")

        # Staff dispatches truck -> logs truck_dispatched Activity, buyer's live status panels update
        User.objects.create_superuser("stafflive", "st@example.com", "pass123")
        self.client.login(username="stafflive", password="pass123")
        self.client.post(reverse("logistics:dispatch", args=[slot.pk]))
        self.assertTrue(Activity.objects.filter(kind="truck_dispatched").exists())

        self.client.login(username="rasoi", password="demo123")
        b_list = self.client.get(reverse("market:order_list_fragment"))
        self.assertContains(b_list, "On the truck")
        b_status = self.client.get(reverse("market:order_status_fragment", args=[order.pk]))
        self.assertContains(b_status, "Confirm delivery")

        # Buyer marks delivered -> live status updates to Delivered
        self.client.post(reverse("market:order_delivered", args=[order.pk]))
        b_status_done = self.client.get(reverse("market:order_status_fragment", args=[order.pk]))
        self.assertContains(b_status_done, "Delivered")

        # Requirement committed-quantity fragment updates on bid accept
        req = Requirement.objects.get(crop__name="Spinach")
        req.min_grade = "B"
        req.save()
        self.client.login(username="harjinder", password="demo123")
        l_spin = Listing.objects.get(farmer__username="harjinder", crop__name="Spinach")
        self.client.post(req.get_absolute_url(), {"listing": l_spin.pk, "quantity_kg_per_week": "50", "price_per_kg": "28", "note": ""})
        bid = req.bids.get()
        self.client.login(username="rasoi", password="demo123")
        self.client.post(reverse("market:bid_decide", args=[bid.pk, "accept"]))
        comm_resp = self.client.get(reverse("market:requirement_committed_fragment", args=[req.pk]))
        self.assertContains(comm_resp, "50 kg committed")
