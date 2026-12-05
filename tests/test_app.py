"""Exercise the Flask routes and input validation without a live TCP server."""

import unittest
from decimal import Decimal
from unittest.mock import patch

import app as web_app


SAMPLE_ITEMS = [
    {
        "item_id": 1,
        "name": "Vintage Lamp",
        "current_price": "25.00",
        "highest_bidder": None,
        "status": "ACTIVE",
    }
]


class InputValidationTests(unittest.TestCase):
    """Verify accepted input and the rejection of malformed form values."""

    def test_username_is_trimmed(self):
        self.assertEqual(web_app.validate_username("  Alice  "), ("Alice", None))

    def test_username_rejects_empty_whitespace_and_protocol_delimiters(self):
        for value in (None, "   ", "Alice Smith", "Alice<Admin>"):
            with self.subTest(value=value):
                username, error = web_app.validate_username(value)
                self.assertIsNone(username)
                self.assertTrue(error)

    def test_username_rejects_values_longer_than_the_limit(self):
        username, error = web_app.validate_username("A" * 31)
        self.assertIsNone(username)
        self.assertIn("30", error)

    def test_bid_amount_accepts_two_decimal_places(self):
        amount, error = web_app.validate_bid_amount("12.30")
        self.assertEqual(amount, Decimal("12.30"))
        self.assertIsNone(error)

    def test_bid_amount_rejects_invalid_non_positive_and_over_precise_values(self):
        for value in ("not-a-number", "0", "-1.00", "1.001", "NaN", "Infinity"):
            with self.subTest(value=value):
                amount, error = web_app.validate_bid_amount(value)
                self.assertIsNone(amount)
                self.assertTrue(error)


class FlaskRouteTests(unittest.TestCase):
    """Verify web responses while replacing network access with controlled data."""

    def setUp(self):
        web_app.app.config.update(TESTING=True)
        self.client = web_app.app.test_client()

    def test_homepage_renders_the_current_items(self):
        with patch.object(web_app, "get_items_from_server", return_value=SAMPLE_ITEMS):
            response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Vintage Lamp", response.data)

    def test_items_api_returns_json_and_disables_caching(self):
        with patch.object(web_app, "get_items_from_server", return_value=SAMPLE_ITEMS):
            response = self.client.get("/api/items")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"items": SAMPLE_ITEMS})
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_items_api_reports_unavailable_server(self):
        with patch.object(
            web_app,
            "get_items_from_server",
            side_effect=ConnectionError("server unavailable"),
        ):
            response = self.client.get("/api/items")

        self.assertEqual(response.status_code, 503)
        self.assertIn("error", response.get_json())

    def test_invalid_bid_is_rejected_before_contacting_the_server(self):
        with patch.object(web_app, "get_items_from_server", return_value=SAMPLE_ITEMS):
            with patch.object(web_app, "send_cot_command") as send_command:
                response = self.client.post(
                    "/bid",
                    data={"username": "Alice Smith", "item_id": "1", "amount": "30"},
                )

        self.assertEqual(response.status_code, 400)
        self.assertIn(b"cannot contain spaces", response.data)
        send_command.assert_not_called()

    def test_valid_bid_is_forwarded_and_confirmation_is_rendered(self):
        with patch.object(
            web_app,
            "send_cot_command",
            return_value="200 BID_ACCEPTED 1 30.00",
        ) as send_command:
            with patch.object(web_app, "get_items_from_server", return_value=SAMPLE_ITEMS):
                response = self.client.post(
                    "/bid",
                    data={"username": "Alice", "item_id": "1", "amount": "30"},
                )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Your bid was accepted", response.data)
        send_command.assert_called_once_with("Alice", "BID 1 30.00")


if __name__ == "__main__":
    unittest.main()
