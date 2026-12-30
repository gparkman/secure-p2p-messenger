import socket
import time
import unittest

from secure_p2p.connection.peer_events import Closed, StatusChanged, TextReceived
from secure_p2p.connection.peer_test_support import HandmadeClient, events_until, wait_for
from secure_p2p.connection.protocol import SETUP_BYTES, Role, Text, encode_message

TAMPERED = StatusChanged("Disconnected. A message failed its integrity check.")


class HostileClientTest(unittest.TestCase):
    def setUp(self):
        self.client = HandmadeClient(self)

    def bodies_until_closed(self):
        self.seen = events_until(self.client.events, Closed)
        return [event.body for event in self.seen if isinstance(event, TextReceived)]

    def test_a_frame_over_the_limit_closes_the_connection(self):
        self.client.connection.sendall((128 * 1024 + 1).to_bytes(4, "big"))
        self.assertIn("over the 131072 byte limit", wait_for(self.client.events, StatusChanged).text)
        self.assertEqual(len(self.client.read_frame()), SETUP_BYTES)
        try:
            self.assertEqual(self.client.connection.recv(1), b"")
        except ConnectionResetError:
            pass  # Windows resets instead when the server closes with bytes unread.

    def test_a_replayed_frame_closes_the_connection(self):
        self.client.complete_handshake()
        frame = self.client.seal(encode_message(Text("once")), 1)
        self.client.connection.sendall(frame + frame)
        self.assertEqual(self.bodies_until_closed(), ["once"])
        self.assertIn(TAMPERED, self.seen)

    def test_a_reflected_frame_closes_the_connection(self):
        self.client.complete_handshake()
        self.client.send(Text("mine"), 1)
        self.client.send(Text("echo"), 2, sender=Role.SERVER)
        self.assertEqual(self.bodies_until_closed(), ["mine"])
        self.assertIn(TAMPERED, self.seen)

    def test_frame_24_uses_the_next_key(self):
        self.client.complete_handshake()
        expected = [f"{sequence}" for sequence in range(1, 49)]
        for sequence, body in enumerate(expected, start=1):
            self.client.send(Text(body), sequence, generation=sequence // 24)
        self.client.connection.shutdown(socket.SHUT_WR)
        self.assertEqual(self.bodies_until_closed(), expected)

    def test_a_message_from_another_version_is_explained(self):
        self.client.complete_handshake()
        self.client.connection.sendall(self.client.seal(b"\x09new kind", 1))
        self.assertEqual(self.bodies_until_closed(), [])
        self.assertIn(StatusChanged("Disconnected. Both people need the same version of the app."), self.seen)

    def test_frames_cut_at_any_point_are_put_back_together(self):
        self.client.complete_handshake()
        first, second = (self.client.seal(encode_message(Text(body)), n) for n, body in ((1, "first"), (2, "second")))
        for piece in (first[:2], first[2:-5], first[-5:] + second):
            self.client.connection.sendall(piece)
            time.sleep(0.05)
        self.client.connection.shutdown(socket.SHUT_WR)
        self.assertEqual(self.bodies_until_closed(), ["first", "second"])


if __name__ == "__main__":
    unittest.main()
