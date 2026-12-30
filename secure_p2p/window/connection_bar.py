import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from secure_p2p.connection.cipher import KeyLength
from secure_p2p.connection.discovery import parse_port
from secure_p2p.connection.peer import TCP_PORT
from secure_p2p.connection.protocol import Role
from secure_p2p.window.theme import ACCENT_BUTTON_STYLE, BUTTON_STYLE, FONT, GAP, px

LABEL_GAP = 5
PASSWORD_MASK = "•"
IP_ENTRY_WIDTH = 14
PORT_ENTRY_WIDTH = 5
PASSWORD_ENTRY_WIDTH = 12
KEY_LENGTHS = (KeyLength.AES_256, KeyLength.AES_128, KeyLength.TRIPLE_DES_56)


class ConnectionBar:
    def __init__(self, parent: tk.Misc, on_start: Callable[[Role], None], on_disconnect: Callable[[], None]):
        self.frame = controls = ttk.Frame(parent)
        self._connection_controls: list[ttk.Widget] = []
        self._key_choice = tk.IntVar(parent, KeyLength.AES_256.value)
        # The right side is packed first and the password last, so the password also gets the width that's left.
        for key_length in reversed(KEY_LENGTHS):
            choice = ttk.Radiobutton(
                controls, text=str(key_length.value), variable=self._key_choice, value=key_length.value
            )
            choice.pack(side=tk.RIGHT, padx=(px(GAP), 0))
            self._connection_controls.append(choice)
        ttk.Label(controls, text="Key Length:").pack(side=tk.RIGHT, padx=(px(GAP), 0))
        self._disconnect_button = ttk.Button(
            controls, text="Disconnect", command=on_disconnect, style=BUTTON_STYLE, state=tk.DISABLED
        )
        self._disconnect_button.pack(side=tk.RIGHT, padx=(px(GAP), 0))
        for text, role in (("Connect", Role.CLIENT), ("Host", Role.SERVER)):
            button = ttk.Button(
                controls, text=text, command=lambda role=role: on_start(role), style=ACCENT_BUTTON_STYLE
            )
            button.pack(side=tk.RIGHT, padx=(px(GAP), 0))
            self._connection_controls.append(button)
        self._server_ip_entry = self._add_entry(controls, "IP:", width=IP_ENTRY_WIDTH)
        self._port_entry = self._add_entry(controls, "Port:", width=PORT_ENTRY_WIDTH)
        self._port_entry.insert(0, str(TCP_PORT))
        self._password_entry = self._add_entry(controls, "Password:", width=PASSWORD_ENTRY_WIDTH, show=PASSWORD_MASK)
        self._password_entry.pack(fill=tk.X, expand=True)

    def _add_entry(self, parent: tk.Misc, label: str, **options) -> ttk.Entry:
        ttk.Label(parent, text=label).pack(side=tk.LEFT, padx=(0, px(LABEL_GAP)))
        entry = ttk.Entry(parent, font=FONT, **options)
        entry.pack(side=tk.LEFT, padx=(0, px(GAP)))
        self._connection_controls.append(entry)
        return entry

    @property
    def password(self) -> str:
        return self._password_entry.get()

    @property
    def port(self) -> int | None:
        return parse_port(self._port_entry.get().strip())

    @property
    def server_ip(self) -> str | None:
        return self._server_ip_entry.get().strip() or None

    @property
    def key_length(self) -> KeyLength:
        return KeyLength(self._key_choice.get())

    @key_length.setter
    def key_length(self, key_length: KeyLength) -> None:
        self._key_choice.set(key_length.value)

    def set_connected(self, is_connected: bool) -> None:
        self._disconnect_button.config(state=tk.NORMAL if is_connected else tk.DISABLED)
        for control in self._connection_controls:
            control.config(state=tk.DISABLED if is_connected else tk.NORMAL)
