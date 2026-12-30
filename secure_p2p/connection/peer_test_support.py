import queue
import socket

from secure_p2p.connection.channel import HELLO, associated_data
from secure_p2p.connection.cipher import KeyLength, SessionCipher
from secure_p2p.connection.discovery import LOOPBACK_ADDRESS, find_local_ip
from secure_p2p.connection.peer import Peer
from secure_p2p.connection.peer_events import Connected
from secure_p2p.connection.protocol import Role, decode_message, decode_setup, encode_message, frame_payload

EVENT_TIMEOUT_SECONDS = 10
PASSWORD = "correct horse"


def find_free_port(kind):
    with socket.socket(socket.AF_INET, kind) as probe:
        probe.bind(("", 0))
        return probe.getsockname()[1]


def find_discovery_port():
    """Finds a port no other running test announces to or searches on, so their hosts and clients can't get mixed up."""
    while True:
        port = find_free_port(socket.SOCK_DGRAM)
        # Peers use this port for UDP only, so holding it for TCP until this process ends keeps it out of other tests.
        reservation = socket.socket()
        try:
            reservation.bind((LOOPBACK_ADDRESS, port))
        except OSError:
            reservation.close()
        else:
            reservation.detach()
            return port


def find_free_ports():
    # Holding the discovery port first keeps the same number from being picked for hosting.
    discovery_port = find_discovery_port()
    return find_free_port(socket.SOCK_STREAM), discovery_port


def start_peer(test, role, ports, key_length=KeyLength.AES_128, password=PASSWORD, server_ip=None):
    events = queue.Queue()
    peer = Peer(role, key_length, password, events.put, *ports, server_ip=server_ip)
    peer.start()
    test.addCleanup(peer.close)
    return peer, events


def start_chat(test):
    ports = find_free_ports()
    server, server_events = start_peer(test, Role.SERVER, ports)
    client, client_events = start_peer(test, Role.CLIENT, ports)
    wait_for(server_events, Connected)
    wait_for(client_events, Connected)
    return server, server_events, client, client_events


def events_until(events, event_type, time_limit=EVENT_TIMEOUT_SECONDS):
    seen = []
    while not isinstance(event := events.get(timeout=time_limit), event_type):
        seen.append(event)
    return seen + [event]


def wait_for(events, event_type):
    return events_until(events, event_type)[-1]


class HandmadeClient:
    def __init__(self, test):
        ports = find_free_ports()
        self.server, self.events = start_peer(test, Role.SERVER, ports)
        self.events.get(timeout=EVENT_TIMEOUT_SECONDS)
        self.connection = socket.create_connection((find_local_ip(), ports[0]), EVENT_TIMEOUT_SECONDS)
        test.addCleanup(self.connection.close)
        self._reader = self.connection.makefile("rb")
        test.addCleanup(self._reader.close)
        self._received_count = 0

    def complete_handshake(self):
        setup = decode_setup(self.read_frame())
        self.cipher = SessionCipher(KeyLength(setup.key_length), PASSWORD, setup.salt, setup.session_id)
        self.connection.sendall(self.seal(HELLO, 0))
        if self._open(self.read_frame()) != HELLO:
            raise AssertionError("the server did not answer the hello")
        wait_for(self.events, Connected)

    def seal(self, plaintext, sequence, sender=Role.CLIENT, generation=0):
        return frame_payload(self.cipher.encrypt(plaintext, associated_data(sender, sequence), generation))

    def send(self, message, sequence, **options):
        self.connection.sendall(self.seal(encode_message(message), sequence, **options))

    def receive(self):
        payload = self.read_frame()
        return decode_message(self._open(payload)) if payload else None

    def read_frame(self):
        return self._reader.read(int.from_bytes(self._reader.read(4), "big"))

    def _open(self, payload):
        sequence = self._received_count
        self._received_count += 1
        return self.cipher.decrypt(payload, associated_data(Role.SERVER, sequence), sequence // 24)
