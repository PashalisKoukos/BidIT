"""Exercise COT/1 validation, auction state changes, and client sessions."""

import copy
import json
import socket
import threading
import time
import unittest
from decimal import Decimal
from unittest.mock import patch

import server


class AuctionDataTests(unittest.TestCase):
    """Verify auction data loading and protocol price formatting."""

    def test_load_items_initializes_active_items_with_decimal_prices(self):
        # A temporary data file makes the test independent of the project data.
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "items.json"
            path.write_text(
                '{"items":[{"item_id":7,"name":"Test item","starting_price":"12.50"}]}',
                encoding="utf-8",
            )
            with patch.object(server, "ITEMS_FILE", path):
                loaded_items = server.load_items()

        self.assertEqual(len(loaded_items), 1)
        self.assertEqual(loaded_items[0]["current_price"], Decimal("12.50"))
        self.assertEqual(loaded_items[0]["status"], "ACTIVE")
        self.assertIsNone(loaded_items[0]["highest_bidder"])

    def test_load_items_rejects_duplicate_ids(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "items.json"
            path.write_text(
                '{"items":['
                '{"item_id":1,"name":"One","starting_price":"1.00"},'
                '{"item_id":1,"name":"Duplicate","starting_price":"2.00"}'
                ']}',
                encoding="utf-8",
            )
            with patch.object(server, "ITEMS_FILE", path):
                with self.assertRaisesRegex(ValueError, "positive and unique"):
                    server.load_items()

    def test_format_price_always_uses_two_decimal_places(self):
        self.assertEqual(server.format_price(Decimal("8")), "8.00")
        self.assertEqual(server.format_price(Decimal("8.5")), "8.50")


class COTProtocolTests(unittest.TestCase):
    """Run client handlers over local sockets to exercise real protocol lines."""

    def setUp(self):
        self.original_items = copy.deepcopy(server.items)
        self.sessions = []
        server.clients.clear()
        server.send_locks.clear()
        for item in server.items:
            item["status"] = "ACTIVE"
            item["current_price"] = Decimal("25.00")
            item["highest_bidder"] = None
            item["auction_end_time"] = time.monotonic() + 120

    def tearDown(self):
        for client_socket, _reader, thread in self.sessions:
            try:
                _reader.close()
            except OSError:
                pass
            try:
                client_socket.close()
            except OSError:
                pass
            thread.join(timeout=1)

        server.clients.clear()
        server.send_locks.clear()
        server.items[:] = self.original_items

    def open_session(self, username=None):
        """Start a handler and return its client socket, reader, and worker."""
        server_socket, client_socket = socket.socketpair()
        reader = client_socket.makefile("r", encoding="utf-8", newline="\n")
        thread = threading.Thread(
            target=server.handle_client,
            args=(server_socket, ("test-client", 0)),
            daemon=True,
        )
        thread.start()
        session = (client_socket, reader, thread)
        self.sessions.append(session)

        if username is not None:
            client_socket.sendall(f"HELLO {username}\n".encode("utf-8"))
            self.assertEqual(reader.readline().rstrip("\r\n"), f"200 WELCOME {username}")

        return session

    @staticmethod
    def send_command(session, command):
        client_socket, reader, _thread = session
        client_socket.sendall(f"{command}\n".encode("utf-8"))
        return reader.readline().rstrip("\r\n")

    def test_commands_require_hello_but_reject_with_a_protocol_response(self):
        session = self.open_session()
        self.assertEqual(self.send_command(session, "GET_ITEMS"), "400 HELLO_REQUIRED")

    def test_hello_and_get_items_return_a_snapshot_without_internal_deadlines(self):
        session = self.open_session("Alice")
        response = self.send_command(session, "GET_ITEMS")

        self.assertTrue(response.startswith("200 ITEMS_LIST "))
        payload = json.loads(response[len("200 ITEMS_LIST "):])
        self.assertEqual(len(payload["items"]), len(server.items))
        self.assertEqual(payload["items"][0]["current_price"], "25.00")
        self.assertNotIn("auction_end_time", payload["items"][0])

    def test_accepted_bid_updates_state_and_broadcasts_to_all_sessions(self):
        bidder = self.open_session("Alice")
        observer = self.open_session("Bob")

        self.assertEqual(self.send_command(bidder, "BID 1 30.00"), "200 BID_ACCEPTED 1 30.00")
        self.assertEqual(
            server.find_item(1)["current_price"],
            Decimal("30.00"),
        )
        self.assertEqual(server.find_item(1)["highest_bidder"], "Alice")
        self.assertEqual(
            bidder[1].readline().rstrip("\r\n"),
            "BROADCAST NEW_BID 1 30.00 Alice",
        )
        self.assertEqual(
            observer[1].readline().rstrip("\r\n"),
            "BROADCAST NEW_BID 1 30.00 Alice",
        )

    def test_invalid_low_missing_and_expired_bids_are_rejected(self):
        session = self.open_session("Alice")

        cases = (
            ("BID 1 NaN", "400 INVALID_REQUEST"),
            ("BID 1 25.00", "400 BID_TOO_LOW 25.00"),
            ("BID 999 30.00", "404 ITEM_NOT_FOUND 999"),
        )
        for command, expected in cases:
            with self.subTest(command=command):
                self.assertEqual(self.send_command(session, command), expected)

        server.find_item(1)["status"] = "EXPIRED"
        self.assertEqual(
            self.send_command(session, "BID 1 30.00"),
            "403 AUCTION_EXPIRED 1",
        )

    def test_duplicate_usernames_are_rejected_case_insensitively(self):
        _first = self.open_session("Alice")
        second = self.open_session()
        second[0].sendall(b"HELLO alice\n")

        self.assertEqual(second[1].readline().rstrip("\r\n"), "409 USERNAME_TAKEN")

    def test_malformed_hello_receives_an_error_before_registration(self):
        session = self.open_session()
        session[0].sendall(b"HELLO\n")

        self.assertEqual(session[1].readline().rstrip("\r\n"), "400 INVALID_REQUEST")

    def test_quit_closes_the_registered_session(self):
        session = self.open_session("Alice")

        self.assertEqual(self.send_command(session, "QUIT"), "200 BYE")
        session[2].join(timeout=1)
        self.assertFalse(session[2].is_alive())


if __name__ == "__main__":
    unittest.main()
