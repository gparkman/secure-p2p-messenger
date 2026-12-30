import time
import tkinter as tk
import unittest
from tkinter import _tkinter, ttk

WAIT_SECONDS = 10
EVENTS_AT_ONCE = 200


def find_all(widget, kind):
    found = [widget] if isinstance(widget, kind) else []
    return found + [each for child in widget.winfo_children() for each in find_all(child, kind)]


def is_shown(widget):
    """Tells whether the widget and everything it sits in are placed in the window."""
    while widget is not widget.winfo_toplevel():
        if not widget.winfo_manager():
            return False
        widget = widget.master
    return True


def text_of(widget):
    return str(widget.cget("text"))


class HiddenWindowTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.close_window)
        self.crashes = []
        self.root.report_callback_exception = lambda *crash: self.crashes.append(crash[1])
        self.addCleanup(lambda: self.assertEqual(self.crashes, []))

    def close_window(self):
        for timer in self.root.tk.splitlist(self.root.tk.call("after", "info")):
            self.root.after_cancel(timer)
        self.root.destroy()

    def handle_events(self):
        # `update()` never returns on macOS once a process has opened a second window.
        for _ in range(EVENTS_AT_ONCE):
            if not self.root.tk.dooneevent(_tkinter.DONT_WAIT):
                return

    def wait_until(self, is_done):
        deadline = time.monotonic() + WAIT_SECONDS
        while not is_done():
            if time.monotonic() > deadline:
                raise AssertionError("it never happened")
            self.handle_events()
            time.sleep(0.005)

    def button(self, text):
        return next(each for each in find_all(self.root, ttk.Button) if text_of(each) == text and is_shown(each))

    def icon_buttons(self, icon, parent=None):
        shown = [button for button in find_all(parent or self.root, ttk.Button) if is_shown(button)]
        return [button for button in shown if str(button.cget("image") and button.cget("image")[0]) == str(icon)]

    def press_return(self, widget, shift=False):
        """Returns whether the widget also adds a line, as Tk does unless the binding says "break".

        A hidden window never gets the keyboard, so this calls the function bound to the key."""
        function = widget.bind("<Return>").split("[")[1].split()[0]
        values = ["0"] * 19
        values[5] = "1" if shift else "0"
        answer = self.root.tk.call(function, *values)
        self.handle_events()
        return str(answer) != "break"
