# Architecture

secure-p2p-messenger is a Tkinter app that lets two people chat and swap files and voice clips over an encrypted, authenticated TCP connection. The chat shows each message's ciphertext under it.

## Where the code lives

```
secure_p2p/
  connection/   # cipher, wire protocol, channel, discovery and session
  voice/        # recording and playing
  window/       # everything on screen
docs/           # architecture
```

- Each layer imports only the ones before it: `protocol.py`, `cipher.py`, `channel.py`, `peer.py`, then the window. `discovery.py` stands alone, and `peer.py` and the window use it.
- `connection/` and `voice/` never import Tkinter or each other. `window/` uses both.
- `protocol.py` is pure. It turns messages into bytes and back.
- Only `window/` touches widgets, and only from the Tk thread. `icons.py` only makes images.
- `Peer` calls `on_event` from background threads.

## Where to make common changes

| Change | Files |
| --- | --- |
| Add a message type | `protocol.py`, then `Peer._receive_until_closed`, then `test_protocol.py` |
| Add a peer event the window shows | `peer_events.py`, `peer.py`, then `ChatWindow._handle_peer_event` |
| Change a cipher or the key derivation | `cipher.py`, then `test_cipher.py` |
| Change the handshake or the rekey interval | `channel.py`, then `test_chat_session.py` |
| Change a time limit | Constants at the top of `peer.py`, or of `audio.py` and `audio_process.py` for sound |
| Change how often the host announces itself | `SOCKET_POLL_SECONDS` in `peer.py`. The client's search uses it too |
| Change a port | `TCP_PORT` in `peer.py`, `DISCOVERY_PORT` in `discovery.py` |
| Change the top row | `connection_bar.py` |
| Change an error sentence | `failures.py` for most connection problems. Search for the words of any other, in `channel.py`, `peer.py` or `chat_window.py` |
| Change recording or playing | `audio.py`, then `audio_process.py` |
| Change the message box | `message_box.py` |
| Change how a message looks | `chat_log.py` |
| Change a colour, font, button or box | `theme.py` |
| Change an icon | `LUCIDE_NAMES` in `icons.py`, and its picture in `lucide_icons/` |

## The main parts

1. `main()` in `__main__.py` creates the Tk root and a `ChatWindow`.
2. `ChatWindow` builds the window from a `ConnectionBar`, a `ChatLog` and a `MessageBox`. **Host** makes a server `Peer` and **Connect** makes a client one, with the chosen key length, password, port and, for a client, an optional server IP.
3. `Peer` runs the session. It accepts or makes the TCP connection, opens a `SecureChannel` on it, and reports `PeerEvent` values. `discovery.py` finds the server when no IP was typed.
4. `SecureChannel` owns everything that must agree about one connection: the socket, the cipher and the frame count in each direction. It sends or reads the setup frame and runs the hello exchange. The counts give each frame its sequence number and key generation.
5. `SessionCipher` turns the password and salt into a master key with PBKDF2, derives each generation's encryption and MAC keys with HKDF, encrypts with CBC and a fresh IV, and tags with HMAC-SHA256.
6. `protocol.py` encodes each `Message` and the `SessionSetup`, splits an `Attachment` into a header and 64 KiB chunks, and `AttachmentAssembler` rebuilds it.
7. `ConnectionBar` holds the IP, port, password and key length, and locks them during a chat, because changing them then would do nothing. `ChatLog` shows the conversation, and `MessageBox` holds the text and attachment being written. `Theme` styles them with images it draws, because macOS ignores the colours of its own buttons. On Windows it also scales the window itself, so text stays sharp.
8. `VoiceRecorder` and `VoicePlayer` in `audio.py` record and play voice clips. Each one runs `audio_process.py` as its own process and kills it to stop, because stopping a stream can freeze a macOS app for good.

## How it runs

- **Tk thread.** Runs every widget update. `ChatWindow._run_ui_calls` drains a queue every 50 ms, and pauses to redraw when many messages arrive at once. Other threads reach the window only through `ChatWindow._call_on_ui`.
- **Peer thread.** One per session. It connects, runs the handshake, then reads frames until the connection ends. A server gives each client 5 seconds to finish the handshake, turns away one that fails, pauses a second and waits for the next. A waiting server also sends `ip:port` over UDP four times a second here. The client ignores any datagram that isn't a valid IP address and port, because any machine on the network can send to the discovery port. A client given a server IP skips discovery.
- **Goodbye.** A side that disconnects sends a goodbye, stops sending, and reads for up to 2 more seconds until the other side hangs up. Closing at once could destroy the last messages.
- **Heartbeat thread.** One per connected session. It sends a heartbeat every 5 seconds, so 15 seconds of silence means the connection is lost.
- **Send threads.** One thread sends texts and the goodbye in the order they were typed, and each attachment gets a short-lived thread, so a slow connection doesn't freeze the window. A text that fails goes back in the message box, and the chat names an attachment that wasn't sent. A lock in the channel keeps frames from interleaving and guards the sent-frame count, and one in the peer lets only one attachment send at a time.
- **Audio.** Each recording and each clip runs in its own process. A recording sends its sound back through a pipe, which a short-lived thread reads. A new clip stops the one playing.

## Why it works this way

- **The key length is in every key's label.** A setup frame changed to ask for a weaker cipher gives the two sides different keys, so the hello fails.
- **Keys are derived again for each frame.** HKDF takes microseconds, so there is no cache to keep right.
- **The client waits 15 seconds to connect and the server 5.** The server checks one client at a time, so a client may have to wait for a silent stranger to time out first.
- **Closing a session closes its listener right away,** so a new session can use the same port at once.
- **A session the user already replaced can still report events.** The window ignores them.
- **A failed attachment is named in the chat.** The message box is already empty by then, so without that line the file would vanish unnoticed.
- **Long text goes into the chat in pieces.** Tk measures everything up to the next change of tags, and on macOS one long paragraph could freeze the window for minutes.
- **The sound bars use the square root of the loudness.** Normal speech is far quieter than the loudest sound a microphone takes, so it would barely move them.
- **A dead audio process explains itself.** The first byte it writes says it started. Anything else is the error message, and a sound card that never answers gives up after a time limit.

## How data moves through it

```mermaid
flowchart LR
    A[ChatWindow] -->|Text or Attachment| B[Peer._send]
    B -->|encode_message| C[SecureChannel.send]
    C -->|encrypt, frame_payload| D[(TCP)]
    D -->|decrypt| E[SecureChannel.receive]
    E -->|decode_message| F[Peer._receive_until_closed]
    F -->|PeerEvent via queue| G[ChatWindow._handle_peer_event]
```

## Wire format

A frame is a 4-byte length followed by its payload. A length over 128 KiB closes the connection, and a send that would exceed it raises `FrameTooLargeError` without sending.

1. **Setup.** The server's first frame is a `SessionSetup`, unencrypted: a 16-byte salt, a 16-byte session id and a 2-byte key length.
2. **Hello.** The client and then the server each send an encrypted `secure-p2p hello`. A side that can't open the other's hello closes the connection, so a wrong password fails before any chat. The server then waits for another client.
3. **Messages.** Every later payload is the IV, the CBC ciphertext and a 32-byte HMAC-SHA256 tag.

The tag also covers the sender's role and the frame's sequence number in its direction. Neither is sent, because each side counts frames itself, so a replayed or reflected frame fails its tag. The hello is frame 0 in each direction. The key generation is the sequence number divided by 24, and HKDF mixes it, the session id and the key length into both keys, so each direction rekeys every 24 frames without any message to agree on it.

Before encryption, every message is one type byte followed by its body:

| Type | Body |
| --- | --- |
| 0, text | UTF-8 text |
| 1, file header | 1 byte that is 1 for a voice clip, a 2-byte name length, the UTF-8 name, an 8-byte size, then the UTF-8 text sent with it, if any |
| 2, chunk | Up to 64 KiB of the file or clip |
| 3, disconnect | Nothing |
| 4, heartbeat | Nothing |

All integers are big-endian, and `test_protocol.py` pins the layouts. The chat shows the hex payload of text and file headers. Chunks don't show, because they would flood it.

## What it stores

Nothing. Messages and received files live in memory until the window closes. The download button writes a file to the Downloads folder, without replacing one that is there. `downloads.py` cleans the name first, because the other side picked it.

## What it depends on

- `cryptography` gives PBKDF2, HKDF, HMAC, AES, TripleDES and PKCS7. Only `cipher.py` imports it. TripleDES needs version 43 or later.
- `sounddevice` and `numpy` record and play audio. Only `audio.py` and `audio_process.py` import them.
- `Pillow` makes image thumbnails, draws the buttons and shrinks the icons. Only `window/` imports it.
- The icons are pictures from Lucide. [Third-party notices](../../third-party-notices.md) has the version and license.

## How the tests are organized

The tests use `unittest` and sit next to the code they test. `run_tests.py` runs what `python -m unittest` would, but four files at a time, because most tests spend their time waiting. Each of its four processes loads every test and is handed one file after another.

- `test_chat_session.py`, `test_hosting_and_joining.py` and `test_hostile_client.py` run real servers and clients on spare ports, so they cover the channel, discovery, typed addresses and TCP too. A hand-made client there sends oversized, replayed and reflected frames, stalls the handshake and goes silent.
- The window tests build the real window, keep it hidden and press its buttons.
- The voice tests run the real audio process with `fake_sound_card/` in place of the `sounddevice` package.
- The real microphone, speakers and the look of the window have no automated tests.

Commands are in [test](../../README.md#test).

## Words this project uses

- Attachment: a file or voice clip with its name, its bytes and the caption sent with it.
- Caption: the text typed in the same message as an attachment. It can be empty.
- Channel: one TCP connection with its cipher and frame counts, open once both sides prove the password.
- Discovery: the server's UDP broadcast of its address and port.
- Frame: a 4-byte length followed by its payload.
- Host: the person who runs the server. The window says host, and the code says server.
- Heartbeat: an empty message that shows the sender is still there.
- Key generation: a frame's sequence number divided by 24. Each generation has its own keys.
- Key length: 256 or 128 for AES, or 56 for TripleDES. The server picks it, and the client follows.
- Salt: 16 random bytes the server sends first, so the same password gives a new master key each session.
- Sequence number: a frame's position in its direction, counted from 0 by both sides and never sent.
- Session id: 16 random bytes the server sends with the salt. HKDF mixes it into every key.
- Staged media: the file or voice clip in the message box, waiting to be sent.
