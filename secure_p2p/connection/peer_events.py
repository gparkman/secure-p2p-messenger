from dataclasses import dataclass

from secure_p2p.connection.cipher import KeyLength
from secure_p2p.connection.protocol import Attachment


@dataclass(frozen=True)
class StatusChanged:
    text: str


@dataclass(frozen=True)
class Connected:
    key_length: KeyLength


@dataclass(frozen=True)
class Closed:
    pass


@dataclass(frozen=True)
class TextSent:
    body: str
    ciphertext: bytes


@dataclass(frozen=True)
class TextReceived:
    body: str
    ciphertext: bytes


@dataclass(frozen=True)
class AttachmentSent:
    attachment: Attachment
    ciphertext: bytes


@dataclass(frozen=True)
class AttachmentReceived:
    attachment: Attachment
    ciphertext: bytes


PeerEvent = StatusChanged | Connected | Closed | TextSent | TextReceived | AttachmentSent | AttachmentReceived
