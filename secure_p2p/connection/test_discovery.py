import socket
import unittest
from unittest import mock

from secure_p2p.connection.discovery import DISCOVERY_PORT, find_local_ip, parse_announcement, parse_port
from secure_p2p.connection.peer import TCP_PORT


class AnnouncementTest(unittest.TestCase):
    def test_parses_only_ip_and_port_announcements(self):
        self.assertEqual(parse_announcement(b"192.168.1.20:5000"), ("192.168.1.20", 5000))
        for junk in (
            b"192.168.1.20",
            b":5000",
            b"host:5000",
            b"10.0.0.1:port",
            b"10.0.0.1:0",
            b"10.0.0.1:70000",
            "10.0.0.1:²".encode(),
            b"\xff\xfe:12",
        ):
            with self.subTest(junk=junk):
                self.assertIsNone(parse_announcement(junk))


class PortTest(unittest.TestCase):
    def test_accepts_exactly_the_real_ports(self):
        self.assertEqual([parse_port(text) for text in ("1", "5000", "65535")], [1, 5000, 65535])
        for text in ("0", "65536", "-1", "+5", "5 0", "5.0", "", "²"):
            with self.subTest(text=text):
                self.assertIsNone(parse_port(text))

    def test_the_default_ports_match_other_copies_of_the_app(self):
        self.assertEqual((TCP_PORT, DISCOVERY_PORT), (5000, 5001))


class LocalIpTest(unittest.TestCase):
    def test_is_an_address_this_computer_can_host_on(self):
        ip = find_local_ip()
        self.assertNotEqual(ip, "0.0.0.0")
        with socket.socket() as host:
            host.bind((ip, 0))

    @mock.patch("secure_p2p.connection.discovery.ROUTE_PROBE_ADDRESS", ("::1", 1))
    def test_without_a_network_it_is_this_computer(self):
        self.assertEqual(find_local_ip(), "127.0.0.1")


if __name__ == "__main__":
    unittest.main()
