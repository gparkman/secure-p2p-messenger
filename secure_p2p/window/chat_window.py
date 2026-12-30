"""Widgets are touched only on the Tk thread. Other threads go through `_call_on_ui`."""

import queue
import threading
import time
import tkinter as tk
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, messagebox

from secure_p2p.connection.discovery import MAX_PORT
from secure_p2p.connection.peer import Peer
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
from secure_p2p.connection.protocol import CHUNK_SIZE, TEXT_ENCODING, Attachment, FrameTooLargeError, Role
from secure_p2p.voice.audio import AudioError, VoicePlayer, VoiceRecorder
from secure_p2p.window.chat_log import YOU, ChatLog
from secure_p2p.window.connection_bar import ConnectionBar
from secure_p2p.window.downloads import save_to_downloads
from secure_p2p.window.message_box import MessageBox, StagedMedia
from secure_p2p.window.theme import GAP, Theme, px

WINDOW_TITLE = "gparkman"
WINDOW_WIDTH = 800
WINDOW_HEIGHT = 600
MIN_WINDOW_HEIGHT = 300
UI_POLL_MS = 50
UI_CALLS_SECONDS = 0.05
REDRAW_MS = 10
SOUND_BAR_COUNT = 7
SOUND_BAR_MS = 80
EDGE_PADDING = 12
FILE_TYPES = [
    ("All Files", "*.*"),
    ("Document Files", "*.txt *.md *.pdf *.docx"),
    ("Audio Files", "*.mp3 *.wav *.aac *.flac"),
    ("Video Files", "*.mp4 *.mov *.avi"),
    ("Image Files", "*.png *.jpg *.jpeg *.gif *.bmp"),
]
SPEAKER_NAMES = {Role.SERVER: "Host", Role.CLIENT: "Client"}


class ChatWindow:
    def __init__(self, root: tk.Tk):
        self._root = root
        self._peer: Peer | None = None
        self._role = Role.SERVER
        self._recorder: VoiceRecorder | None = None
        self._player = VoicePlayer()
        self._ui_calls: queue.SimpleQueue[tuple[Callable, tuple]] = queue.SimpleQueue()
        self._outbox: queue.Queue[tuple[Callable, tuple]] = queue.Queue()

        root.title(WINDOW_TITLE)
        root.geometry(f"{px(WINDOW_WIDTH)}x{px(WINDOW_HEIGHT)}")
        theme = Theme(root)
        self._connection_bar = ConnectionBar(root, on_start=self._start_session, on_disconnect=self._disconnect)
        self._connection_bar.frame.pack(fill=tk.X, padx=px(EDGE_PADDING), pady=(px(EDGE_PADDING), px(GAP)))
        self._message_box = MessageBox(
            root,
            theme,
            on_send=self._send_message,
            on_attach=self._browse_for_file,
            on_record=self._toggle_recording,
        )
        # Packed first, so a short window shrinks the chat instead of cutting this off.
        self._message_box.frame.pack(side=tk.BOTTOM, fill=tk.X, padx=px(EDGE_PADDING), pady=(px(GAP), px(EDGE_PADDING)))
        self._chat_log = ChatLog(root, theme, on_play=self._play_voice, on_download=self._save_attachment)
        self._chat_log.frame.pack(fill=tk.BOTH, expand=True, padx=px(EDGE_PADDING))
        self._chat_log.add_status("Not connected")
        self._widen_to_fit()
        self._run_ui_calls()
        threading.Thread(target=self._run_outbox, daemon=True).start()

    def _widen_to_fit(self) -> None:
        """The macOS font is wider than the Windows one, so the top row can need more than the usual width."""
        self._root.update_idletasks()
        width = max(px(WINDOW_WIDTH), self._root.winfo_reqwidth())
        self._root.minsize(width, px(MIN_WINDOW_HEIGHT))
        self._root.geometry(f"{width}x{px(WINDOW_HEIGHT)}")

    def _call_on_ui(self, function: Callable, *arguments) -> None:
        self._ui_calls.put((function, arguments))

    def _run_ui_calls(self) -> None:
        deadline = time.monotonic() + UI_CALLS_SECONDS
        try:
            while not self._ui_calls.empty() and time.monotonic() < deadline:
                function, arguments = self._ui_calls.get()
                function(*arguments)
        finally:
            self._root.after(UI_POLL_MS if self._ui_calls.empty() else REDRAW_MS, self._run_ui_calls)

    def _run_outbox(self) -> None:
        while True:
            function, arguments = self._outbox.get()
            function(*arguments)

    def _start_session(self, role: Role) -> None:
        if not self._connection_bar.password:
            messagebox.showerror("Missing Password", "Both people type the same password before connecting.")
            return
        port = self._connection_bar.port
        if port is None:
            messagebox.showerror("Invalid Port", f"The port is a whole number from 1 to {MAX_PORT}.")
            return
        if self._peer is not None:
            self._peer.close()
        self._role = role
        peer = Peer(
            role,
            self._connection_bar.key_length,
            self._connection_bar.password,
            lambda event: self._call_on_ui(self._handle_peer_event, peer, event),
            tcp_port=port,
            server_ip=self._connection_bar.server_ip if role is Role.CLIENT else None,
        )
        self._peer = peer
        peer.start()

    def _disconnect(self) -> None:
        if self._peer is not None:
            self._outbox.put((self._peer.close, (True,)))
        self._connection_bar.set_connected(False)
        self._chat_log.add_status("You disconnected.")

    def _handle_peer_event(self, peer: Peer, event: PeerEvent) -> None:
        if peer is not self._peer:
            return
        their_name = SPEAKER_NAMES[self._role.other]
        match event:
            case StatusChanged(text):
                self._chat_log.add_status(text)
            case Connected(key_length):
                self._connection_bar.key_length = key_length
                self._connection_bar.set_connected(True)
                self._message_box.focus()
            case Closed():
                self._connection_bar.set_connected(False)
            case TextSent(body, ciphertext):
                self._chat_log.add_message(YOU, body, ciphertext)
            case TextReceived(body, ciphertext):
                self._chat_log.add_message(their_name, body, ciphertext)
            case AttachmentSent(attachment, ciphertext):
                self._chat_log.add_attachment(YOU, attachment, ciphertext)
            case AttachmentReceived(attachment, ciphertext):
                self._chat_log.add_attachment(their_name, attachment, ciphertext)

    def _require_connected_peer(self) -> Peer | None:
        if self._peer is None or not self._peer.is_connected:
            messagebox.showerror("Not Connected", "Connect to someone before you send a message.")
            return None
        return self._peer

    def _send_message(self) -> None:
        body, staged = self._message_box.text, self._message_box.staged
        if not body and staged is None:
            return
        peer = self._require_connected_peer()
        if peer is None:
            return
        if staged is None:
            self._outbox.put((self._send_text, (peer, body)))
        elif len(body.encode(TEXT_ENCODING)) > CHUNK_SIZE:
            messagebox.showerror("Message Too Long", f"Text sent with a file can be up to {CHUNK_SIZE} bytes.")
            return
        else:
            self._message_box.stage(None)
            threading.Thread(target=self._send_staged, args=(peer, staged, body), daemon=True).start()
        self._message_box.text = ""

    def _send_text(self, peer: Peer, body: str) -> None:
        try:
            peer.send_text(body)
        except FrameTooLargeError as error:
            self._call_on_ui(self._return_text, body, "Message Too Long", f"Split it into shorter messages: {error}")
        except Exception as error:
            self._call_on_ui(self._return_text, body, "Transmission Error", _explain_send_failure(peer, error))

    def _return_text(self, body: str, title: str, problem: str) -> None:
        self._message_box.text = f"{body}\n{self._message_box.text}".strip()
        messagebox.showerror(title, problem)

    def _browse_for_file(self) -> None:
        chosen = filedialog.askopenfilename(filetypes=FILE_TYPES)
        if chosen:
            self._message_box.stage(Path(chosen))

    def _toggle_recording(self) -> None:
        if self._recorder is None:
            recorder = VoiceRecorder()
            try:
                recorder.start()
            except AudioError as error:
                messagebox.showerror("Audio Error", str(error))
                return
            self._recorder = recorder
            self._show_loudness(deque([0.0] * SOUND_BAR_COUNT, maxlen=SOUND_BAR_COUNT), recorder)
            return
        wav_bytes = self._recorder.stop()
        self._recorder = None
        self._message_box.show_microphone()
        if wav_bytes:
            self._message_box.stage(Attachment.voice(wav_bytes))

    def _show_loudness(self, loudnesses: deque[float], recorder: VoiceRecorder) -> None:
        if recorder is not self._recorder:
            return
        loudnesses.append(recorder.loudness)
        self._message_box.show_sound_bars(loudnesses)
        self._root.after(SOUND_BAR_MS, self._show_loudness, loudnesses, recorder)

    def _send_staged(self, peer: Peer, staged: StagedMedia, caption: str) -> None:
        try:
            attachment = staged if isinstance(staged, Attachment) else Attachment(staged.name, staged.read_bytes())
        except (OSError, MemoryError) as error:
            reason = error.strerror if isinstance(error, OSError) else "it is too large"
            self._call_on_ui(self._return_text, caption, "File Error", f"Could not read {staged.name}: {reason}")
            return
        try:
            peer.send_attachment(replace(attachment, caption=caption))
        except Exception as error:
            quoted_caption = f' with "{caption}"' if caption else ""
            self._call_on_ui(
                self._chat_log.add_status,
                f"Not sent: {attachment.name}{quoted_caption}. {_explain_send_failure(peer, error)}",
            )

    def _save_attachment(self, attachment: Attachment) -> None:
        try:
            path = save_to_downloads(attachment)
        except OSError as error:
            messagebox.showerror("File Error", f"Could not save {attachment.name}: {error.strerror}")
            return
        self._chat_log.add_status(f"Saved {path.name} to {path.parent}")

    def _play_voice(self, attachment: Attachment) -> None:
        try:
            self._player.play(attachment.content)
        except AudioError as error:
            messagebox.showerror("Playback Error", str(error))

    def stop_audio(self) -> None:
        self._player.stop()
        if self._recorder is not None:
            self._recorder.stop()


def _explain_send_failure(peer: Peer, error: Exception) -> str:
    return str(error) if peer.is_connected else "The chat ended first."
