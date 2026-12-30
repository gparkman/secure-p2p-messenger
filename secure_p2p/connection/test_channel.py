import os
import socket
import threading
import time
import unittest
from unittest import mock

from secure_p2p.connection.channel import HELLO, SecureChannel, associated_data
from secure_p2p.connection.cipher import KeyLength
from secure_p2p.connection.protocol import FRAME_LENGTH_BYTES, SETUP_BYTES, Role, decode_setup


class SecureChannelTest(unittest.TestCase):
    def setUp(self):
        self.server_socket, self.client_socket = socket.socketpair()
        self.addCleanup(self.server_socket.close)
        self.addCleanup(self.client_socket.close)

    def agree(self, connection, role, seconds=10):
        return SecureChannel.agree(connection, role, KeyLength.AES_256, "correct horse", time.monotonic() + seconds)

    def open_channels(self):
        return self.agree(self.server_socket, Role.SERVER), self.agree(self.client_socket, Role.CLIENT)

    def test_both_directions_carry_the_payload_that_send_returns(self):
        server, client = self.open_channels()
        for sender, receiver in ((server, client), (client, server)):
            payload = sender.send(b"hello")
            self.assertEqual(receiver.receive(), (payload, b"hello"))

    def test_every_session_gets_new_keys(self):
        setups = []
        for _ in range(2):
            self.agree(self.server_socket, Role.SERVER)
            with self.client_socket.makefile("rb") as frame:
                setups.append(decode_setup(frame.read(FRAME_LENGTH_BYTES + SETUP_BYTES)[FRAME_LENGTH_BYTES:]))
        self.assertNotEqual(setups[0].salt, setups[1].salt)
        self.assertNotEqual(setups[0].session_id, setups[1].session_id)

    def test_two_threads_can_send_at_once(self):
        server, client = self.open_channels()
        encrypt = server._cipher.encrypt

        def encrypt_slowly(*arguments):
            time.sleep(0.05)
            return encrypt(*arguments)

        with mock.patch.object(server._cipher, "encrypt", encrypt_slowly):
            senders = [threading.Thread(target=server.send, args=(body,)) for body in (b"one", b"two")]
            for sender in senders:
                sender.start()
            for sender in senders:
                sender.join()
        self.assertCountEqual([client.receive()[1] for _ in senders], [b"one", b"two"])

    def test_a_host_that_hangs_up_before_its_setup_is_reported(self):
        self.server_socket.close()
        with self.assertRaisesRegex(ConnectionError, r"^The host hung up\.$"):
            self.agree(self.client_socket, Role.CLIENT)

    def test_a_deadline_that_has_passed_is_a_timeout(self):
        self.agree(self.server_socket, Role.SERVER)
        with self.assertRaises(TimeoutError):
            self.agree(self.client_socket, Role.CLIENT, seconds=-1)

    def test_a_send_that_fails_halfway_ends_the_connection(self):
        server, _ = self.open_channels()
        self.server_socket.settimeout(0.2)
        with self.assertRaises(OSError):
            for _ in range(1000):
                server.send(os.urandom(100_000))
        self.client_socket.settimeout(3)
        while self.client_socket.recv(1 << 20):
            pass

    def test_the_hello_is_the_one_other_copies_send(self):
        self.assertEqual(HELLO, b"secure-p2p hello")

    def test_a_frame_is_bound_to_its_sender_and_place(self):
        self.assertEqual(associated_data(Role.CLIENT, 1), b"client\0\0\0\0\0\0\0\x01")
        self.assertEqual(associated_data(Role.SERVER, 258), b"server\0\0\0\0\0\0\x01\x02")


if __name__ == "__main__":
    unittest.main()
