import socket
import sys
import threading
import time
from collections.abc import Callable

from secure_p2p.connection.channel import SecureChannel, hang_up
from secure_p2p.connection.cipher import KeyLength
from secure_p2p.connection.discovery import (
    DATAGRAM_BYTES,
    DISCOVERY_PORT,
    announce_server,
    bind_announcement_listener,
    find_local_ip,
    parse_announcement,
)
from secure_p2p.connection.failures import CONNECTION_LOST, explain_failure
from secure_p2p.connection.peer_events import (
    AttachmentReceived,
    AttachmentSent,
    Closed,
    Connected,
    PeerEvent,
    StatusChanged,
    TextReceived,
    TextSent,
)
from secure_p2p.connection.protocol import (
    Attachment,
    AttachmentAssembler,
    Chunk,
    Disconnect,
    Heartbeat,
    Message,
    Role,
    Text,
    TransferStart,
    decode_message,
    encode_message,
    split_attachment,
)

TCP_PORT = 5000
SOCKET_POLL_SECONDS = 0.25
HEARTBEAT_INTERVAL_SECONDS = 5.0
SILENCE_LIMIT_SECONDS = 15.0
CONNECT_TIMEOUT_SECONDS = 10.0
SERVER_HANDSHAKE_SECONDS = 5.0
CLIENT_HANDSHAKE_SECONDS = 15.0
FAILED_HANDSHAKE_PAUSE_SECONDS = 1.0
GOODBYE_SECONDS = 2.0


class NotConnectedError(RuntimeError):
    pass


class Peer:
    def __init__(
        self,
        role: Role,
        key_length: KeyLength,
        password: str,
        on_event: Callable[[PeerEvent], None],
        tcp_port: int = TCP_PORT,
        discovery_port: int = DISCOVERY_PORT,
        server_ip: str | None = None,
    ):
        self._role = role
        self._key_length = key_length
        self._password = password
        self._on_event = on_event
        self._tcp_port = tcp_port
        self._discovery_port = discovery_port
        self._server_ip = server_ip
        self._stopped = threading.Event()
        self._is_leaving = False
        self._connection: socket.socket | None = None
        self._channel: SecureChannel | None = None
        self._listener: socket.socket | None = None
        self._socket_lock = threading.Lock()
        self._attachment_lock = threading.Lock()

    @property
    def is_connected(self) -> bool:
        return self._channel is not None and not self._is_leaving and not self._stopped.is_set()

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def send_text(self, body: str) -> None:
        self._on_event(TextSent(body, self._send(Text(body))))

    def send_attachment(self, attachment: Attachment) -> None:
        with self._attachment_lock:
            messages = split_attachment(attachment)
            self._on_event(AttachmentSent(attachment, self._send(next(messages))))
            for chunk in messages:
                self._send(chunk)

    def close(self, should_notify_peer: bool = False) -> None:
        if should_notify_peer and self.is_connected:
            self._say_goodbye()
        self._stopped.set()
        with self._socket_lock:
            if self._listener is not None:
                # On Linux, closing alone keeps the port taken until `accept` times out.
                hang_up(self._listener)
                self._listener.close()
        if self._connection is not None:
            hang_up(self._connection)
            # That wakes the peer thread, which closes the connection. On macOS and Linux, closing it here too could
            # leave that thread waiting until its time limit. On Windows, only closing it wakes that thread.
            if sys.platform == "win32":
                self._connection.close()

    def _say_goodbye(self) -> None:
        """Closing with unread data resets the connection, which can destroy the last messages in both directions. So
        this side only stops sending, and the peer thread keeps reading until the other side hangs up."""
        self._is_leaving = True
        try:
            self._send(Disconnect())
            self._connection.shutdown(socket.SHUT_WR)
        except (OSError, NotConnectedError):
            return
        self._stopped.wait(GOODBYE_SECONDS)

    def _run(self) -> None:
        try:
            self._channel = self._accept_client() if self._role is Role.SERVER else self._connect_to_server()
            if self._channel is not None:
                self._on_event(Connected(self._channel.key_length))
                threading.Thread(target=self._send_heartbeats, daemon=True).start()
                self._receive_until_closed(self._channel)
        except (OSError, ValueError) as error:
            if not self._stopped.is_set() and not self._is_leaving:
                self._report(self._describe_failure(error))
        finally:
            self._stopped.set()
            if self._connection is not None:
                self._connection.close()
            self._on_event(Closed())

    def _report(self, status: str) -> None:
        self._on_event(StatusChanged(status))

    def _describe_failure(self, error: Exception) -> str:
        if self._channel is not None:
            return f"Disconnected. {explain_failure(error)}"
        if self._role is Role.SERVER:
            return f"Could not host. {explain_failure(error)}"
        return f"Could not connect. {explain_failure(error)}"

    def _open_channel(self, connection: socket.socket, time_limit: float) -> SecureChannel:
        with self._socket_lock:
            if self._stopped.is_set():
                connection.close()
                raise ConnectionAbortedError("the session was closed while connecting")
            self._connection = connection
        connection.settimeout(time_limit)
        deadline = time.monotonic() + time_limit
        channel = SecureChannel.agree(connection, self._role, self._key_length, self._password, deadline)
        channel.confirm_password(deadline)
        connection.settimeout(SILENCE_LIMIT_SECONDS)
        return channel

    def _accept_client(self) -> SecureChannel | None:
        local_ip = find_local_ip()
        listener = self._hold_listener(lambda: socket.create_server((local_ip, self._tcp_port)))
        if listener is None:
            return None
        with listener:
            listener.settimeout(SOCKET_POLL_SECONDS)
            self._report(f"Hosting on {local_ip}:{self._tcp_port}. Waiting for someone to connect...")
            while not self._stopped.is_set():
                announce_server(local_ip, self._tcp_port, self._discovery_port)
                try:
                    connection, address = listener.accept()
                except TimeoutError:
                    continue
                try:
                    channel = self._open_channel(connection, SERVER_HANDSHAKE_SECONDS)
                except (OSError, ValueError) as error:
                    connection.close()
                    if not self._stopped.is_set():
                        is_too_slow = isinstance(error, TimeoutError)
                        reason = "They took too long to send the password." if is_too_slow else explain_failure(error)
                        self._report(f"Turned away {address[0]}. {reason} Still waiting...")
                        self._stopped.wait(FAILED_HANDSHAKE_PAUSE_SECONDS)
                    continue
                self._report(f"Connected to {address[0]}")
                return channel
        return None

    def _connect_to_server(self) -> SecureChannel | None:
        if self._server_ip:
            address = (self._server_ip, self._tcp_port)
            self._report(f"Connecting to {address[0]}:{address[1]}...")
        else:
            address = self._discover_server()
            if address is None or self._stopped.is_set():
                return None
            self._report(f"Found the host at {address[0]}:{address[1]}. Connecting...")
        connection = socket.create_connection(address, CONNECT_TIMEOUT_SECONDS)
        channel = self._open_channel(connection, CLIENT_HANDSHAKE_SECONDS)
        self._report(f"Connected to {address[0]}")
        return channel

    def _discover_server(self) -> tuple[str, int] | None:
        self._report("Searching for the host on the local network...")
        try:
            listener = self._hold_listener(lambda: bind_announcement_listener(self._discovery_port))
        except OSError as error:
            self._report(f"Could not search the local network. {explain_failure(error)}")
            return None
        if listener is None:
            return None
        with listener:
            listener.settimeout(SOCKET_POLL_SECONDS)
            while not self._stopped.is_set():
                try:
                    datagram, _ = listener.recvfrom(DATAGRAM_BYTES)
                except TimeoutError:
                    continue
                address = parse_announcement(datagram)
                if address is not None:
                    return address
        return None

    def _hold_listener(self, open_listener: Callable[[], socket.socket]) -> socket.socket | None:
        with self._socket_lock:
            if self._stopped.is_set():
                return None
            self._listener = open_listener()
            return self._listener

    def _receive_until_closed(self, channel: SecureChannel) -> None:
        assembler = AttachmentAssembler()
        header_ciphertext = b""
        while not self._stopped.is_set():
            try:
                received = channel.receive()
            except TimeoutError as error:
                raise ConnectionError(
                    f"Nothing arrived for {SILENCE_LIMIT_SECONDS:.0f} seconds, so the connection was lost."
                ) from error
            if received is None:
                raise ConnectionError(CONNECTION_LOST)
            ciphertext, plaintext = received
            message = decode_message(plaintext)
            finished = None
            match message:
                case Text(body):
                    self._on_event(TextReceived(body, ciphertext))
                case TransferStart():
                    header_ciphertext = ciphertext
                    finished = assembler.start(message)
                case Chunk():
                    finished = assembler.add_chunk(message)
                case Disconnect():
                    self._report("The other side disconnected.")
                    return
                case Heartbeat():
                    pass
            if finished is not None:
                self._on_event(AttachmentReceived(finished, header_ciphertext))

    def _send_heartbeats(self) -> None:
        while not self._stopped.wait(HEARTBEAT_INTERVAL_SECONDS):
            try:
                self._send(Heartbeat())
            except (OSError, NotConnectedError):
                return

    def _send(self, message: Message) -> bytes:
        channel = self._channel
        is_too_late = self._is_leaving and not isinstance(message, Disconnect)
        if channel is None or self._stopped.is_set() or is_too_late:
            raise NotConnectedError("No active connection!")
        return channel.send(encode_message(message))
