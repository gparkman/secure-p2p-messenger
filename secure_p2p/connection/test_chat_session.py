import contextlib
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from secure_p2p.connection.peer import NotConnectedError
from secure_p2p.connection.peer_events import (
    AttachmentReceived,
    AttachmentSent,
    Closed,
    StatusChanged,
    TextReceived,
    TextSent,
)
from secure_p2p.connection.peer_test_support import (
    EVENT_TIMEOUT_SECONDS,
    HandmadeClient,
    events_until,
    start_chat,
    wait_for,
)
from secure_p2p.connection.protocol import Attachment, Disconnect, FrameTooLargeError, Heartbeat, Text

# The pause lets every thread finish starting, because Python 3.10 can crash if it ends while one starts.
PROGRAM_THAT_ENDS_DURING_A_CHAT = """
import time
import unittest
from secure_p2p.connection.peer_test_support import start_chat
start_chat(unittest.TestCase())
time.sleep(0.2)
print("chat open")
"""


class ChatTest(unittest.TestCase):
    def setUp(self):
        self.server, self.server_events, self.client, self.client_events = start_chat(self)

    def test_text_reaches_the_other_side_both_ways(self):
        self.assertTrue(self.server.is_connected and self.client.is_connected)
        self.client.send_text("hello server")
        self.assertEqual(wait_for(self.server_events, TextReceived).body, "hello server")
        self.server.send_text("hello client ✓")
        self.assertEqual(wait_for(self.client_events, TextReceived).body, "hello client ✓")

    def test_both_sides_report_a_message_with_the_same_ciphertext(self):
        self.client.send_text("secret")
        self.client.send_attachment(Attachment("notes.txt", b"file bytes", caption="secret too"))
        for sent_type, received_type in ((TextSent, TextReceived), (AttachmentSent, AttachmentReceived)):
            with self.subTest(sent_type.__name__):
                sent = wait_for(self.client_events, sent_type)
                received = wait_for(self.server_events, received_type)
                self.assertEqual(vars(sent), vars(received))
                self.assertTrue(sent.ciphertext)
                self.assertNotIn(b"secret", sent.ciphertext)

    def test_keys_change_while_both_sides_send_at_once(self):
        expected = [f"{index}" for index in range(72)]
        senders = [
            threading.Thread(target=lambda peer=peer: [peer.send_text(body) for body in expected])
            for peer in (self.client, self.server)
        ]
        for sender in senders:
            sender.start()
        for sender in senders:
            sender.join()
        for events in (self.server_events, self.client_events):
            self.assertEqual([wait_for(events, TextReceived).body for _ in expected], expected)

    def test_file_and_voice_arrive_whole(self):
        photo = Attachment("photo.png", bytes(range(256)) * 1024, caption="look at this ✓")
        voice = Attachment.voice(b"RIFF" + bytes(1000))
        self.server.send_attachment(photo)
        self.server.send_attachment(voice)
        self.assertEqual(wait_for(self.client_events, AttachmentReceived).attachment, photo)
        self.assertEqual(wait_for(self.client_events, AttachmentReceived).attachment, voice)

    def test_two_attachments_sent_at_once_arrive_whole(self):
        attachments = [Attachment(name, name.encode() * 200_000) for name in ("a", "b")]
        senders = [threading.Thread(target=self.server.send_attachment, args=(each,)) for each in attachments]
        send = self.server._send

        def send_slowly(message):
            time.sleep(0.02)
            return send(message)

        with mock.patch.object(self.server, "_send", send_slowly):
            for sender in senders:
                sender.start()
            for sender in senders:
                sender.join()
        received = [wait_for(self.client_events, AttachmentReceived).attachment for _ in attachments]
        self.assertCountEqual(received, attachments)

    def test_a_text_too_long_for_one_frame_is_refused_and_the_chat_goes_on(self):
        with self.assertRaises(FrameTooLargeError):
            self.client.send_text("x" * 128 * 1024)
        self.client.send_text("short")
        self.assertEqual(wait_for(self.server_events, TextReceived).body, "short")


class LeavingTest(unittest.TestCase):
    def test_the_other_side_is_told(self):
        server, server_events, client, _ = start_chat(self)
        client.close(should_notify_peer=True)
        self.assertEqual(events_until(server_events, Closed), [StatusChanged("The other side disconnected."), Closed()])
        self.assertFalse(server.is_connected)
        with self.assertRaisesRegex(NotConnectedError, "^No active connection!$"):
            server.send_text("anyone there?")

    def test_the_last_texts_arrive_while_the_other_side_is_sending(self):
        server, server_events, client, client_events = start_chat(self)

        def keep_sending():
            with contextlib.suppress(OSError, NotConnectedError):
                while True:
                    server.send_text("z" * 3000)

        threading.Thread(target=keep_sending, daemon=True).start()
        wait_for(client_events, TextReceived)
        expected = [f"last {index}" for index in range(20)]
        for body in expected:
            client.send_text(body)
        client.close(should_notify_peer=True)
        self.assertEqual([wait_for(server_events, TextReceived).body for _ in expected], expected)

    @mock.patch("secure_p2p.connection.peer.GOODBYE_SECONDS", 5.0)
    def test_a_side_that_leaves_stops_sending_but_reads_until_the_other_hangs_up(self):
        other = HandmadeClient(self)
        other.complete_handshake()
        leaving = threading.Thread(target=other.server.close, args=(True,))
        leaving.start()
        started = time.monotonic()
        self.assertEqual(other.receive(), Disconnect())
        with self.assertRaises(NotConnectedError):
            other.server.send_text("one more")
        self.assertIsNone(other.receive())
        for sequence in range(1, 16):
            other.send(Text("still sending"), sequence)
            time.sleep(0.02)
        self.assertTrue(leaving.is_alive())
        other.connection.close()
        other._reader.close()
        leaving.join(EVENT_TIMEOUT_SECONDS)
        self.assertLess(time.monotonic() - started, 4)
        seen = events_until(other.events, Closed)
        self.assertEqual([event.body for event in seen if isinstance(event, TextReceived)], ["still sending"] * 15)
        statuses = [event.text for event in seen if isinstance(event, StatusChanged)]
        self.assertFalse([status for status in statuses if "Disconnected" in status], statuses)

    def test_a_side_that_leaves_gives_up_waiting_after_two_seconds(self):
        other = HandmadeClient(self)
        other.complete_handshake()
        started = time.monotonic()
        other.server.close(should_notify_peer=True)
        self.assertAlmostEqual(time.monotonic() - started, 2, delta=0.5)
        events_until(other.events, Closed, time_limit=1)

    def test_closing_without_a_goodbye_looks_like_a_lost_connection(self):
        _, server_events, client, _ = start_chat(self)
        client.close()
        self.assertFalse(client.is_connected)
        expected = [StatusChanged("Disconnected. The connection was lost."), Closed()]
        self.assertEqual(events_until(server_events, Closed), expected)

    def test_only_the_peer_thread_closes_a_connection_except_on_windows(self):
        server, server_events, _, _ = start_chat(self)
        connection = server._connection
        closed_by = []

        def close():
            closed_by.append(threading.current_thread())
            connection.close()

        server._connection = mock.Mock(wraps=connection, close=close)
        server.close()
        wait_for(server_events, Closed)
        self.assertEqual(connection.fileno(), -1)
        self.assertEqual(threading.current_thread() in closed_by, sys.platform == "win32")

    def test_a_program_can_end_during_a_chat(self):
        program = [sys.executable, "-c", PROGRAM_THAT_ENDS_DURING_A_CHAT]
        ended = subprocess.run(program, capture_output=True, text=True, timeout=EVENT_TIMEOUT_SECONDS)
        self.assertEqual((ended.returncode, ended.stdout), (0, "chat open\n"), ended.stderr)


class QuietChatTest(unittest.TestCase):
    @mock.patch("secure_p2p.connection.peer.SILENCE_LIMIT_SECONDS", 1.0)
    def test_a_connection_that_goes_silent_is_reported(self):
        silent = HandmadeClient(self)
        silent.complete_handshake()
        seen = events_until(silent.events, Closed, time_limit=3)
        expected = "Disconnected. Nothing arrived for 1 seconds, so the connection was lost."
        self.assertEqual(seen[-2:], [StatusChanged(expected), Closed()])

    @mock.patch("secure_p2p.connection.peer.SILENCE_LIMIT_SECONDS", 0.5)
    @mock.patch("secure_p2p.connection.peer.HEARTBEAT_INTERVAL_SECONDS", 0.05)
    def test_heartbeats_keep_a_quiet_chat_open(self):
        server, server_events, client, client_events = start_chat(self)
        time.sleep(1.2)
        self.assertTrue(server.is_connected and client.is_connected)
        self.assertTrue(server_events.empty() and client_events.empty())
        client.send_text("still here")
        self.assertEqual(wait_for(server_events, TextReceived).body, "still here")

    @mock.patch("secure_p2p.connection.peer.HEARTBEAT_INTERVAL_SECONDS", 0.05)
    def test_the_other_side_receives_heartbeats(self):
        quiet = HandmadeClient(self)
        quiet.complete_handshake()
        self.assertEqual([quiet.receive() for _ in range(3)], [Heartbeat()] * 3)


if __name__ == "__main__":
    unittest.main()
