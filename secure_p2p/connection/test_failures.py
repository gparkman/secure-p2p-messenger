import errno
import socket
import unittest

from secure_p2p.connection.failures import explain_failure
from secure_p2p.connection.protocol import MalformedMessageError


class ExplainFailureTest(unittest.TestCase):
    def test_every_common_failure_gets_a_plain_sentence(self):
        for error, expected in (
            (ConnectionRefusedError(), "Nobody is hosting there right now."),
            (TimeoutError(), "Nobody answered. Check the IP and port."),
            (ConnectionResetError(), "The connection was lost."),
            (ConnectionAbortedError(), "The connection was lost."),
            (BrokenPipeError(), "The connection was lost."),
            (MalformedMessageError("junk"), "Both people need the same version of the app."),
            (socket.gaierror(), "That IP isn't valid."),
            (OSError(errno.EADDRINUSE, ""), "That port is already in use. Pick another one."),
            (PermissionError(), "This computer doesn't allow that port. Pick another one."),
            (OSError(errno.ENETUNREACH, ""), "This computer can't reach that IP."),
            (OSError(errno.EHOSTUNREACH, ""), "This computer can't reach that IP."),
            (OSError(errno.EADDRNOTAVAIL, ""), "This computer can't reach that IP."),
            (ValueError("They typed a different password."), "They typed a different password."),
        ):
            with self.subTest(error=repr(error)):
                self.assertEqual(explain_failure(error), expected)


if __name__ == "__main__":
    unittest.main()
