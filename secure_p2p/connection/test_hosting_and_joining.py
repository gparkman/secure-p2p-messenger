import os
import queue
import socket
import sys
import threading
import time
import unittest
from unittest import mock

from secure_p2p.connection.cipher import KeyLength
from secure_p2p.connection.discovery import find_local_ip
from secure_p2p.connection.peer import (
    CLIENT_HANDSHAKE_SECONDS,
    CONNECT_TIMEOUT_SECONDS,
    FAILED_HANDSHAKE_PAUSE_SECONDS,
    HEARTBEAT_INTERVAL_SECONDS,
    SERVER_HANDSHAKE_SECONDS,
    SILENCE_LIMIT_SECONDS,
    SOCKET_POLL_SECONDS,
    NotConnectedError,
)
from secure_p2p.connection.peer_events import Closed, Connected, StatusChanged, TextReceived
from secure_p2p.connection.peer_test_support import (
    EVENT_TIMEOUT_SECONDS,
    events_until,
    find_discovery_port,
    find_free_port,
    find_free_ports,
    start_peer,
    wait_for,
)
from secure_p2p.connection.protocol import Role, SessionSetup, encode_setup, frame_payload

PORT_IN_USE = "That port is already in use. Pick another one."
# Windows gives a different reason when another program holds the search port.
PORT_NOT_ALLOWED = "This computer doesn't allow that port. Pick another one."
SEARCH_PORT_IN_USE = PORT_NOT_ALLOWED if sys.platform == "win32" else PORT_IN_USE


def statuses_until(events, event_type):
    return [event.text for event in events_until(events, event_type) if isinstance(event, StatusChanged)]


class JoiningTest(unittest.TestCase):
    def setUp(self):
        self.ip = find_local_ip()

    def test_a_typed_ip_connects_without_discovery(self):
        port, discovery_port = find_free_ports()
        _, server_events = start_peer(self, Role.SERVER, (port, discovery_port))
        first = server_events.get(timeout=EVENT_TIMEOUT_SECONDS).text
        self.assertEqual(first, f"Hosting on {self.ip}:{port}. Waiting for someone to connect...")
        _, events = start_peer(self, Role.CLIENT, (port, find_discovery_port()), server_ip=self.ip)
        expected = [f"Connecting to {self.ip}:{port}...", f"Connected to {self.ip}"]
        self.assertEqual(statuses_until(events, Connected), expected)
        self.assertEqual(statuses_until(server_events, Connected), [f"Connected to {self.ip}"])

    def test_discovery_finds_a_server_on_another_port(self):
        port, discovery_port = find_free_ports()
        start_peer(self, Role.SERVER, (port, discovery_port))
        client, events = start_peer(self, Role.CLIENT, (find_free_port(socket.SOCK_STREAM), discovery_port))
        expected = [
            "Searching for the host on the local network...",
            f"Found the host at {self.ip}:{port}. Connecting...",
            f"Connected to {self.ip}",
        ]
        self.assertEqual(statuses_until(events, Connected), expected)
        self.assertTrue(client.is_connected)

    def test_other_programs_messages_do_not_end_the_search(self):
        ports = find_free_ports()
        _, events = start_peer(self, Role.CLIENT, ports)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other_program:
            # The search takes a moment to start listening, and nothing says when it does.
            for _ in range(10):
                other_program.sendto(b"hello printers", ("127.0.0.1", ports[1]))
                time.sleep(0.03)
        start_peer(self, Role.SERVER, ports)
        self.assertIn(f"Connected to {self.ip}", statuses_until(events, (Connected, Closed)))

    def test_a_host_that_does_not_know_the_password_is_refused(self):
        with socket.create_server((self.ip, 0)) as host:
            _, events = start_peer(self, Role.CLIENT, (host.getsockname()[1],), server_ip=self.ip)
            connection, _ = host.accept()
            with connection:
                connection.sendall(frame_payload(encode_setup(SessionSetup(os.urandom(16), os.urandom(16), 256))))
                connection.sendall(frame_payload(os.urandom(80)))
                seen = events_until(events, (Connected, Closed))
        expected = "Could not connect. They typed a different password."
        self.assertEqual(seen[1:], [StatusChanged(expected), Closed()])

    @mock.patch("secure_p2p.connection.peer.SOCKET_POLL_SECONDS", 0.1)
    def test_either_side_can_start_long_before_the_other(self):
        for first, second in ((Role.SERVER, Role.CLIENT), (Role.CLIENT, Role.SERVER)):
            with self.subTest(first=first):
                ports = find_free_ports()
                _, first_events = start_peer(self, first, ports)
                time.sleep(0.4)
                start_peer(self, second, ports)
                wait_for(first_events, Connected)

    def test_the_client_follows_the_servers_key_length(self):
        ports = find_free_ports()
        _, server_events = start_peer(self, Role.SERVER, ports, key_length=KeyLength.TRIPLE_DES_56)
        client, client_events = start_peer(self, Role.CLIENT, ports, key_length=KeyLength.AES_128)
        self.assertEqual(wait_for(client_events, Connected).key_length, KeyLength.TRIPLE_DES_56)
        client.send_text("same cipher")
        self.assertEqual(wait_for(server_events, TextReceived).body, "same cipher")

    def test_a_refused_connection_is_explained_in_plain_words(self):
        _, events = start_peer(self, Role.CLIENT, find_free_ports(), server_ip=self.ip)
        self.assertEqual(statuses_until(events, Closed)[-1], "Could not connect. Nobody is hosting there right now.")

    def test_a_client_closed_while_connecting_never_joins(self):
        ports = find_free_ports()
        _, server_events = start_peer(self, Role.SERVER, ports)
        server_events.get(timeout=EVENT_TIMEOUT_SECONDS)
        connect, is_connecting, may_finish = socket.create_connection, threading.Event(), threading.Event()

        def connect_slowly(*arguments):
            is_connecting.set()
            may_finish.wait(EVENT_TIMEOUT_SECONDS)
            return connect(*arguments)

        with mock.patch("secure_p2p.connection.peer.socket.create_connection", connect_slowly):
            client, events = start_peer(self, Role.CLIENT, ports, server_ip=self.ip)
            self.assertTrue(is_connecting.wait(EVENT_TIMEOUT_SECONDS))
            client.close()
            may_finish.set()
            seen = events_until(events, Closed)
        self.assertEqual(seen, [StatusChanged(f"Connecting to {self.ip}:{ports[0]}..."), Closed()])


class PortTest(unittest.TestCase):
    def test_a_new_session_can_reuse_the_ports_at_once(self):
        ports = find_free_ports()
        for role, expected in ((Role.SERVER, "Hosting on"), (Role.CLIENT, "Searching for the host")):
            with self.subTest(role=role):
                first, first_events = start_peer(self, role, ports)
                first_events.get(timeout=EVENT_TIMEOUT_SECONDS)
                first.close()
                second, second_events = start_peer(self, role, ports)
                self.assertIn(expected, second_events.get(timeout=EVENT_TIMEOUT_SECONDS).text)
                self.assertEqual(events_until(first_events, Closed, time_limit=3), [Closed()])
                with self.assertRaises(queue.Empty):
                    second_events.get(timeout=0.3)
                second.close()

    @mock.patch("secure_p2p.connection.peer.bind_announcement_listener", side_effect=OSError)
    @mock.patch("secure_p2p.connection.peer.socket.create_connection", side_effect=OSError)
    def test_without_a_port_it_uses_the_apps_own(self, connect, search):
        for server_ip in ("192.0.2.1", None):
            _, events = start_peer(self, Role.CLIENT, (), server_ip=server_ip)
            wait_for(events, Closed)
        self.assertEqual(connect.call_args.args[0], ("192.0.2.1", 5000))
        search.assert_called_once_with(5001)

    def test_a_port_another_program_holds_is_explained(self):
        for role, kind, ip, expected in (
            (Role.SERVER, socket.SOCK_STREAM, find_local_ip(), f"Could not host. {PORT_IN_USE}"),
            (Role.CLIENT, socket.SOCK_DGRAM, "", f"Could not search the local network. {SEARCH_PORT_IN_USE}"),
        ):
            with self.subTest(role=role), socket.socket(socket.AF_INET, kind) as holder:
                holder.bind((ip, 0))
                if kind is socket.SOCK_STREAM:
                    holder.listen()
                held = holder.getsockname()[1]
                ports = (held, find_discovery_port()) if role is Role.SERVER else (held, held)
                _, events = start_peer(self, role, ports)
                self.assertEqual(statuses_until(events, Closed)[-1], expected)


class TimeLimitTest(unittest.TestCase):
    """The other tests shorten the limits, so only this one sees the real ones."""

    def test_a_stranger_cannot_hold_the_host_or_guess_quickly(self):
        self.assertLessEqual(SERVER_HANDSHAKE_SECONDS, 5)
        self.assertGreaterEqual(FAILED_HANDSHAKE_PAUSE_SECONDS, 1)

    def test_a_client_outlasts_a_stranger_who_came_first(self):
        host_is_busy = SERVER_HANDSHAKE_SECONDS + FAILED_HANDSHAKE_PAUSE_SECONDS
        self.assertGreater(CLIENT_HANDSHAKE_SECONDS, 2 * host_is_busy)

    def test_a_person_hears_within_15_seconds_that_it_failed(self):
        self.assertLessEqual(max(CONNECT_TIMEOUT_SECONDS, CLIENT_HANDSHAKE_SECONDS, SILENCE_LIMIT_SECONDS), 15)

    def test_the_host_announces_itself_four_times_a_second(self):
        self.assertLessEqual(SOCKET_POLL_SECONDS, 0.25)

    def test_a_quiet_chat_stays_open(self):
        self.assertGreater(SILENCE_LIMIT_SECONDS, 2 * HEARTBEAT_INTERVAL_SECONDS)


@mock.patch("secure_p2p.connection.peer.FAILED_HANDSHAKE_PAUSE_SECONDS", 0.1)
class WrongPasswordTest(unittest.TestCase):
    def setUp(self):
        self.ip, self.ports = find_local_ip(), find_free_ports()
        _, self.server_events = start_peer(self, Role.SERVER, self.ports)
        self.server_events.get(timeout=EVENT_TIMEOUT_SECONDS)

    def test_it_fails_before_the_chat_opens(self):
        client, events = start_peer(self, Role.CLIENT, self.ports, password="wrong guess", server_ip=self.ip)
        seen = events_until(events, Closed)
        expected = "Could not connect. The password is probably wrong."
        self.assertEqual(seen[1:], [StatusChanged(expected), Closed()])
        with self.assertRaises(NotConnectedError):
            client.send_text("anyone there?")

    def test_the_server_keeps_waiting_for_the_right_one(self):
        start_peer(self, Role.CLIENT, self.ports, password="wrong guess", server_ip=self.ip)
        turned_away = f"Turned away {self.ip}. They typed a different password. Still waiting..."
        self.assertEqual(self.server_events.get(timeout=EVENT_TIMEOUT_SECONDS).text, turned_away)
        client, client_events = start_peer(self, Role.CLIENT, self.ports, server_ip=self.ip)
        wait_for(self.server_events, Connected)
        wait_for(client_events, Connected)
        client.send_text("right one")
        self.assertEqual(wait_for(self.server_events, TextReceived).body, "right one")

    def test_the_next_guess_has_to_wait(self):
        with mock.patch("secure_p2p.connection.peer.FAILED_HANDSHAKE_PAUSE_SECONDS", 0.8):
            start_peer(self, Role.CLIENT, self.ports, password="wrong guess", server_ip=self.ip)
            self.server_events.get(timeout=EVENT_TIMEOUT_SECONDS)
            turned_away_at = time.monotonic()
            with socket.create_connection((self.ip, self.ports[0]), EVENT_TIMEOUT_SECONDS) as next_guess:
                next_guess.recv(1)
            self.assertGreater(time.monotonic() - turned_away_at, 0.6)


class SlowStrangerTest(unittest.TestCase):
    def check_a_real_client_gets_in(self, stranger_sends):
        # Only the stranger gets the short limit. A real client can need longer than this on a slow computer.
        short_limit = mock.patch("secure_p2p.connection.peer.SERVER_HANDSHAKE_SECONDS", 0.6)
        short_limit.start()
        self.addCleanup(short_limit.stop)
        ports, ip = find_free_ports(), find_local_ip()
        _, server_events = start_peer(self, Role.SERVER, ports)
        server_events.get(timeout=EVENT_TIMEOUT_SECONDS)
        with socket.create_connection((ip, ports[0])) as stranger:
            is_done = threading.Event()
            trickle = threading.Thread(target=self.trickle, args=(stranger, stranger_sends, is_done))
            trickle.start()
            self.addCleanup(is_done.set)
            client, events = start_peer(self, Role.CLIENT, ports, server_ip=ip)
            turned_away = f"Turned away {ip}. They took too long to send the password. Still waiting..."
            self.assertEqual(server_events.get(timeout=EVENT_TIMEOUT_SECONDS).text, turned_away)
            short_limit.stop()
            wait_for(events, Connected)
            is_done.set()
            trickle.join()
        self.assertTrue(client.is_connected)

    def trickle(self, stranger, stranger_sends, is_done):
        if stranger_sends:
            stranger.sendall((128 * 1024).to_bytes(4, "big"))
        while stranger_sends and not is_done.wait(0.1):
            try:
                stranger.sendall(b"\0")
            except OSError:
                return

    def test_a_silent_one_is_dropped(self):
        self.check_a_real_client_gets_in(stranger_sends=False)

    def test_one_that_trickles_bytes_is_dropped(self):
        self.check_a_real_client_gets_in(stranger_sends=True)


if __name__ == "__main__":
    unittest.main()
