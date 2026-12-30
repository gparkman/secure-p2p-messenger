import functools
import re
import tkinter as tk
from pathlib import Path
from tempfile import TemporaryDirectory
from tkinter import ttk
from unittest import mock

from secure_p2p.connection.cipher import KeyLength
from secure_p2p.connection.discovery import find_local_ip
from secure_p2p.connection.peer_events import Connected, StatusChanged
from secure_p2p.connection.peer_test_support import PASSWORD, events_until, find_free_ports, start_peer, wait_for
from secure_p2p.connection.protocol import Role
from secure_p2p.window.chat_window import ChatWindow
from secure_p2p.window.downloads import save_to_downloads
from secure_p2p.window.window_test_support import HiddenWindowTest, find_all, text_of


class ChatWindowTest(HiddenWindowTest):
    def setUp(self):
        super().setUp()
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.errors = []
        for name, replacement in (
            ("chat_window.messagebox.showerror", lambda *error: self.errors.append(error)),
            ("chat_window.save_to_downloads", functools.partial(save_to_downloads, folder=self.folder / "Downloads")),
        ):
            patch = mock.patch(f"secure_p2p.window.{name}", replacement)
            patch.start()
            self.addCleanup(patch.stop)
        # Keeps the tests from inviting other copies of the app on this network.
        quiet = mock.patch("secure_p2p.connection.peer.announce_server")
        quiet.start()
        self.addCleanup(quiet.stop)
        self.window = ChatWindow(self.root)
        self.addCleanup(lambda: self.window._peer and self.window._peer.close())
        self.icons = self.window._chat_log._theme.icons
        self.log, self.typing_area = self.find_text_areas()
        self.ports, self.ip = find_free_ports(), find_local_ip()

    def find_text_areas(self):
        areas = find_all(self.root, tk.Text)
        return sorted(areas, key=lambda area: str(area.cget("state")) != "disabled")

    def entry(self, label):
        """Finds the box that follows this label in the top row."""
        labels = [each for each in find_all(self.root, ttk.Label) if text_of(each) == label]
        row = labels[0].master.winfo_children()
        return row[row.index(labels[0]) + 1]

    def fill(self, label, value):
        self.entry(label).delete(0, tk.END)
        self.entry(label).insert(0, value)

    def chosen_key_length(self):
        return [text_of(each) for each in find_all(self.root, ttk.Radiobutton) if each.instate(["selected"])]

    def lines(self):
        return self.log.get("1.0", tk.END).split("\n")[:-2]

    def wait_for_line(self, pattern):
        self.wait_until(lambda: any(re.fullmatch(pattern, line) for line in self.lines()))

    def start_chat(self, other_role=Role.CLIENT, key_length=KeyLength.AES_128):
        """Presses the button and connects a real session on the other side."""
        self.fill("Port:", str(self.ports[0]))
        self.fill("Password:", PASSWORD)
        if other_role is Role.CLIENT:
            hosting = f"Hosting on {self.ip}:{self.ports[0]}. Waiting for someone to connect..."
            earlier = self.lines().count(hosting)
            self.button("Host").invoke()
            self.wait_until(lambda: self.lines().count(hosting) > earlier)
        self.other, self.events = start_peer(self, other_role, self.ports, key_length, server_ip=self.ip)
        if other_role is Role.SERVER:
            events_until(self.events, StatusChanged)
            self.fill("IP:", self.ip)
            self.button("Connect").invoke()
        self.wait_until(lambda: self.button("Disconnect").instate(["!disabled"]))
        wait_for(self.events, Connected)

    def send(self, body):
        self.typing_area.delete("1.0", tk.END)
        self.typing_area.insert("1.0", body)
        self.press_return(self.typing_area)

    def typed(self):
        return self.typing_area.get("1.0", tk.END).strip()
