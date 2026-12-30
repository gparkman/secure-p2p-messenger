import errno
import socket

from secure_p2p.connection.protocol import MalformedMessageError

CONNECTION_LOST = "The connection was lost."


def explain_failure(error: Exception) -> str:
    match error:
        case ConnectionRefusedError():
            return "Nobody is hosting there right now."
        case TimeoutError():
            return "Nobody answered. Check the IP and port."
        case ConnectionResetError() | ConnectionAbortedError() | BrokenPipeError():
            return CONNECTION_LOST
        case MalformedMessageError():
            return "Both people need the same version of the app."
        case socket.gaierror():
            return "That IP isn't valid."
        case OSError(errno=errno.EADDRINUSE):
            return "That port is already in use. Pick another one."
        case PermissionError():
            return "This computer doesn't allow that port. Pick another one."
        case OSError(errno=errno.ENETUNREACH | errno.EHOSTUNREACH | errno.EADDRNOTAVAIL):
            return "This computer can't reach that IP."
    return str(error)
