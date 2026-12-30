import re
import threading
import time
import unittest
from pathlib import Path
from tkinter import ttk
from unittest import mock

from secure_p2p.connection.cipher import KeyLength
from secure_p2p.connection.peer import NotConnectedError
from secure_p2p.connection.peer_events import AttachmentReceived, Closed, Connected, StatusChanged, TextReceived
from secure_p2p.connection.peer_test_support import PASSWORD, events_until, find_free_ports, start_peer, wait_for
from secure_p2p.connection.protocol import Attachment, Role
from secure_p2p.window.chat_window_test_support import ChatWindowTest
from secure_p2p.window.window_test_support import WAIT_SECONDS, find_all, text_of

HEX = "[0-9a-f]+"


class ConnectingTest(ChatWindowTest):
    def test_the_window_starts_ready_to_connect(self):
        self.assertEqual(self.root.title(), "gparkman")
        self.assertEqual(self.lines(), ["Not connected"])
        self.assertEqual((self.entry("Port:").get(), self.entry("IP:").get()), ("5000", ""))
        self.assertEqual(self.chosen_key_length(), ["256"])
        self.assertEqual(self.entry("Password:").cget("show"), "•")
        self.assertTrue(self.button("Disconnect").instate(["disabled"]))
        self.assertTrue(self.button("Host").instate(["!disabled"]))

    def test_a_missing_password_or_wrong_port_is_explained(self):
        self.button("Host").invoke()
        self.fill("Password:", PASSWORD)
        for port in ("", "0", "65536", "port"):
            self.fill("Port:", port)
            self.button("Connect").invoke()
        self.assertEqual(
            self.errors,
            [("Missing Password", "Both people type the same password before connecting.")]
            + [("Invalid Port", "The port is a whole number from 1 to 65535.")] * 4,
        )
        self.handle_events()
        self.assertEqual(self.lines(), ["Not connected"])

    def test_only_the_password_keeps_the_spaces_around_it(self):
        for label, value in (("Port:", " 5055 "), ("IP:", " 192.168.1.20 "), ("Password:", " secret ")):
            self.fill(label, value)
        typed = self.window._connection_bar
        self.assertEqual((typed.port, typed.server_ip, typed.password), (5055, "192.168.1.20", " secret "))
        self.fill("IP:", "  ")
        self.assertIsNone(typed.server_ip)

    def test_hosting_a_chat_locks_the_top_row_until_it_ends(self):
        self.start_chat()
        self.wait_for_line(f"Connected to {self.ip}")
        locked = [self.entry(label) for label in ("IP:", "Port:", "Password:")]
        locked += [self.button("Host"), self.button("Connect"), *find_all(self.root, ttk.Radiobutton)]
        self.assertEqual(len(locked), 8)
        self.assertTrue(all(control.instate(["disabled"]) for control in locked))
        self.button("Disconnect").invoke()
        self.assertEqual(self.lines()[-1], "You disconnected.")
        self.assertTrue(all(control.instate(["!disabled"]) for control in locked))
        self.assertTrue(self.button("Disconnect").instate(["disabled"]))
        self.assertIn(StatusChanged("The other side disconnected."), events_until(self.events, Closed))

    def test_a_client_shows_the_hosts_key_length(self):
        self.start_chat(Role.SERVER, KeyLength.TRIPLE_DES_56)
        self.assertEqual(self.chosen_key_length(), ["56"])
        self.assertIn(f"Connecting to {self.ip}:{self.ports[0]}...", self.lines())

    def test_a_host_uses_the_chosen_key_length(self):
        next(each for each in find_all(self.root, ttk.Radiobutton) if text_of(each) == "128").invoke()
        self.fill("Port:", str(self.ports[0]))
        self.fill("Password:", PASSWORD)
        self.button("Host").invoke()
        self.wait_for_line("Hosting on .*")
        _, events = start_peer(self, Role.CLIENT, self.ports, KeyLength.AES_256, server_ip=self.ip)
        self.assertEqual(wait_for(events, Connected).key_length, KeyLength.AES_128)

    def test_the_top_row_unlocks_when_the_other_side_leaves(self):
        self.start_chat()
        self.other.close(should_notify_peer=True)
        self.wait_until(lambda: self.button("Host").instate(["!disabled"]))
        self.assertEqual(self.lines()[-1], "The other side disconnected.")

    def test_hosting_again_replaces_the_session(self):
        self.fill("Port:", str(self.ports[0]))
        self.fill("Password:", PASSWORD)
        self.button("Host").invoke()
        self.wait_for_line("Hosting on .*")
        replaced = self.window._peer
        self.start_chat()
        self.window._handle_peer_event(replaced, Closed())
        self.assertTrue(self.button("Disconnect").instate(["!disabled"]))
        self.send("still works")
        self.assertEqual(wait_for(self.events, TextReceived).body, "still works")
        self.assertFalse([line for line in self.lines() if "Could not host" in line])


class SendingTest(ChatWindowTest):
    def attach(self, path):
        picker = "secure_p2p.window.chat_window.filedialog.askopenfilename"
        with mock.patch(picker, return_value=str(path)) as picker:
            self.icon_buttons(self.icons["attach"])[0].invoke()
        return picker.call_args.kwargs

    def make_file(self, content=b"file bytes"):
        path = self.folder / "notes.txt"
        path.write_bytes(content)
        return path

    def test_both_sides_see_each_message_with_its_ciphertext(self):
        for role, them in ((Role.CLIENT, "Client"), (Role.SERVER, "Host")):
            with self.subTest(them=them):
                self.start_chat(role)
                self.send("hello\nthere ✓")
                self.assertEqual(self.typed(), "")
                received = wait_for(self.events, TextReceived)
                self.assertEqual(received.body, "hello\nthere ✓")
                self.wait_for_line(re.escape(f"[CIPHERTEXT] {received.ciphertext.hex()}"))
                self.assertEqual(self.lines()[-3:-1], ["[You]: hello", "there ✓"])
                self.other.send_text("hi back")
                self.wait_for_line(re.escape(f"[{them}]: hi back"))
                self.assertRegex(self.lines()[-1], rf"^\[CIPHERTEXT\] {HEX}$")
                self.button("Disconnect").invoke()
                events_until(self.events, Closed)
                self.ports = find_free_ports()

    def test_messages_keep_their_order_and_none_is_lost(self):
        self.start_chat()
        expected = [f"{index}" for index in range(150)]
        for body in expected:
            self.send(body)
            self.other.send_text(body)
        self.assertEqual([wait_for(self.events, TextReceived).body for _ in expected], expected)
        self.wait_until(lambda: self.lines().count("[Client]: 149") and self.lines().count("[You]: 149"))
        for name in ("You", "Client"):
            shown = [line.split(": ")[1] for line in self.lines() if line.startswith(f"[{name}]")]
            self.assertEqual(shown, expected)

    def test_a_slow_message_still_arrives_before_the_next_one(self):
        self.start_chat()
        send_text, can_send = self.window._peer.send_text, threading.Event()

        def send_slowly(body):
            if body == "first":
                can_send.wait(WAIT_SECONDS)
            send_text(body)

        with mock.patch.object(self.window._peer, "send_text", send_slowly):
            self.send("first")
            self.send("second")
            threading.Timer(0.2, can_send.set).start()
            self.assertEqual([wait_for(self.events, TextReceived).body for _ in range(2)], ["first", "second"])

    def test_a_flood_of_messages_lets_the_window_redraw(self):
        shown = []
        for index in range(10):
            self.window._call_on_ui(lambda index=index: (time.sleep(0.02), shown.append(index)))
        self.window._run_ui_calls()
        self.assertLess(len(shown), 10)
        self.wait_until(lambda: shown == list(range(10)))

    def test_a_file_goes_with_its_text_and_can_be_saved(self):
        self.start_chat()
        self.attach(self.make_file())
        self.send("read this")
        expected = Attachment("notes.txt", b"file bytes", caption="read this")
        self.assertEqual(wait_for(self.events, AttachmentReceived).attachment, expected)
        self.wait_for_line(re.escape("[You]: read this"))
        self.assertEqual((self.typed(), self.window._message_box.staged), ("", None))
        self.other.send_attachment(Attachment("photo.txt", b"theirs"))
        self.wait_until(lambda: len(self.icon_buttons(self.icons["download"], self.log)) == 2)
        self.icon_buttons(self.icons["download"], self.log)[1].invoke()
        saved = self.folder / "Downloads" / "photo.txt"
        self.assertEqual(saved.read_bytes(), b"theirs")
        self.assertEqual(self.lines()[-1], f"Saved photo.txt to {saved.parent}")

    def test_choosing_no_file_attaches_nothing(self):
        offered = self.attach("")["filetypes"]
        self.assertIsNone(self.window._message_box.staged)
        expected = {
            "All Files": "*.*",
            "Document Files": "*.txt *.md *.pdf *.docx",
            "Audio Files": "*.mp3 *.wav *.aac *.flac",
            "Video Files": "*.mp4 *.mov *.avi",
            "Image Files": "*.png *.jpg *.jpeg *.gif *.bmp",
        }
        self.assertEqual(dict(offered), expected)

    def test_an_empty_message_is_not_sent(self):
        self.start_chat()
        self.send("  \n ")
        self.send("real")
        self.assertEqual(wait_for(self.events, TextReceived).body, "real")
        self.assertEqual(self.errors, [])

    def test_sending_before_connecting_keeps_the_message(self):
        self.send("too early")
        self.assertEqual(self.errors, [("Not Connected", "Connect to someone before you send a message.")])
        self.assertEqual(self.typed(), "too early")

    def test_a_message_that_is_too_long_comes_back(self):
        self.start_chat()
        send_text, has_typed = self.window._peer.send_text, threading.Event()

        def send_after_typing(body):
            has_typed.wait(WAIT_SECONDS)
            send_text(body)

        with mock.patch.object(self.window._peer, "send_text", send_after_typing):
            self.send("x" * 131_072)
            self.typing_area.insert("1.0", "typed since")
            has_typed.set()
            self.wait_until(lambda: self.errors)
        self.assertEqual(self.errors[0][0], "Message Too Long")
        self.assertRegex(
            self.errors[0][1],
            r"^Split it into shorter messages: that is \d+ bytes encrypted, over the 131072 byte limit$",
        )
        self.assertEqual(self.typed(), "x" * 131_072 + "\ntyped since")

    def test_text_with_a_file_can_be_up_to_64_kib(self):
        self.start_chat()
        self.attach(self.make_file())
        self.send("x" * 65_537)
        self.assertEqual(self.errors, [("Message Too Long", "Text sent with a file can be up to 65536 bytes.")])
        self.assertEqual(len(self.typed()), 65_537)
        self.send("x" * 65_536)
        self.assertEqual(len(wait_for(self.events, AttachmentReceived).attachment.caption), 65_536)

    def test_a_file_that_is_gone_is_explained_and_its_text_comes_back(self):
        self.start_chat()
        path = self.make_file()
        self.attach(path)
        path.unlink()
        self.send("read this")
        self.wait_until(lambda: self.errors)
        self.assertEqual(self.errors, [("File Error", "Could not read notes.txt: No such file or directory")])
        self.assertEqual(self.typed(), "read this")

    def test_a_file_that_is_too_large_to_read_is_explained(self):
        self.start_chat()
        self.attach(self.make_file())
        with mock.patch.object(Path, "read_bytes", side_effect=MemoryError):
            self.send("read this")
            self.wait_until(lambda: self.errors)
        self.assertEqual(self.errors, [("File Error", "Could not read notes.txt: it is too large")])

    def test_a_file_that_could_not_be_sent_is_named(self):
        self.start_chat()
        self.attach(self.make_file())
        with mock.patch.object(self.window._peer, "send_attachment", side_effect=OSError("the cable is out")):
            self.press_return(self.typing_area)
            self.wait_for_line("Not sent: notes.txt. the cable is out")

    def test_what_could_not_be_sent_is_named(self):
        self.start_chat()
        with mock.patch.object(self.window._peer, "send_text", side_effect=OSError("the cable is out")):
            self.send("lost text")
            self.wait_until(lambda: self.errors)
        self.assertEqual((self.errors, self.typed()), ([("Transmission Error", "the cable is out")], "lost text"))
        peer = self.window._peer

        def end_the_chat(_):
            peer.close()
            raise NotConnectedError("No active connection!")

        self.attach(self.make_file())
        with mock.patch.object(peer, "send_attachment", end_the_chat):
            self.press_return(self.typing_area)
            self.wait_until(lambda: not peer.is_connected)
        self.wait_for_line(re.escape('Not sent: notes.txt with "lost text". The chat ended first.'))

    def test_a_file_that_cannot_be_saved_is_explained(self):
        (self.folder / "Downloads").write_text("a file is in the way")
        self.window._save_attachment(Attachment("photo.txt", b"theirs"))
        with self.assertRaises(FileExistsError) as reason:
            (self.folder / "Downloads").mkdir()
        self.assertEqual(self.errors, [("File Error", f"Could not save photo.txt: {reason.exception.strerror}")])

    def test_one_failure_does_not_stop_the_window(self):
        def fail():
            raise RuntimeError("on purpose")

        self.window._call_on_ui(fail)
        self.window._call_on_ui(self.window._chat_log.add_status, "after the failure")
        self.wait_for_line("after the failure")
        self.assertEqual([str(crash) for crash in self.crashes], ["on purpose"])
        self.crashes.clear()


if __name__ == "__main__":
    unittest.main()
