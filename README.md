# Group Chat (Python)

A small terminal-based group chat room. A central server relays messages
between multiple connected clients in real time over TCP sockets, using one
handler thread per client. An "admin" user can moderate the room (kick, ban,
unban, inspect users). Two variants are provided:

- **Plaintext** (`*_without_encryption.py`) — pure Python standard library,
  no dependencies.
- **Encrypted** (`*_with_encryption.py`) — same protocol but every message is
  wrapped with [Fernet](https://cryptography.io/en/latest/fernet/) symmetric
  encryption. Requires the `cryptography` package.

Messages use a simple length-prefixed framing protocol (4-byte big-endian
length header + payload) so they survive TCP's lack of message boundaries.

## Architecture

```mermaid
flowchart LR
    subgraph Clients
        C1["Client"]
        C2["Client"]
        ADM["Admin client"]
    end

    subgraph ServerProcess["Central TCP server (single process)"]
        direction TB
        ACC["accept() loop<br/>user_management()"]
        T1["Handler thread"]
        T2["Handler thread"]
        T3["Handler thread"]
        BR{{"broadcast()"}}
        ACC -->|"one handler thread per client"| T1
        ACC --> T2
        ACC --> T3
        T1 --> BR
        T2 --> BR
        T3 --> BR
    end

    C1 <-->|"length-prefixed frames"| ACC
    C2 <--> ACC
    ADM <-->|"admin: /kick /ban /unban /info /show"| ACC
    BR -.->|"relay to all other clients"| C1
    BR -.-> C2
    BR -.-> ADM

    NOTE>"Two variants, same protocol:<br/>plaintext OR Fernet-encrypted frames"]
    ServerProcess -.- NOTE
```

Each client keeps two threads of its own (one reading from the socket, one
reading your keyboard). On the server, every accepted connection gets its own
handler thread; a shared lock guards the client/nickname lists and a separate
send lock keeps length-prefixed frames from different threads from
interleaving on the wire.

## Requirements

- Python 3.8+
- For the encrypted variant only: `pip install -r requirements.txt`
  (installs `cryptography`). The plaintext variant needs nothing beyond the
  standard library.

## Running

Start the server first, then one or more clients. Pick a matching pair —
plaintext client with plaintext server, or encrypted client with encrypted
server.

**Server:**

```bash
python3 server_without_encryption.py
# or
python3 server_with_encryption.py
```

The server prints its hostname, IP and port on startup. Share that IP and
port with the clients.

**Client:**

```bash
python3 client_without_encryption.py
# or
python3 client_with_encryption.py
```

You will be prompted for a nickname, then the server IP and port. Type a
message and press Enter to send. Type `bye` to leave.

To join as the moderator, use the nickname `admin`; you will be prompted for
the admin password (default `adminpass`, see configuration below).

## Screenshots

<!--
Drop terminal screenshots into docs/screenshots/ and reference them here,
for example:

![Server startup](docs/screenshots/server.png)
![Two clients chatting](docs/screenshots/chat.png)
![Admin kicking a user](docs/screenshots/admin.png)
-->

## Configuration

All settings are optional environment variables:

| Variable         | Applies to        | Default                         | Purpose                                              |
|------------------|-------------------|---------------------------------|------------------------------------------------------|
| `CHAT_HOST`      | server + client   | server: `""` (all interfaces)   | Bind/connect address. Set to `127.0.0.1` for local only. |
| `CHAT_PORT`      | server + client   | server: first free port ≥ 8000  | Fixed port instead of auto-select / prompt.          |
| `ADMIN_PASSWORD` | server            | `adminpass`                     | Admin login password.                                |
| `CHAT_KEY`       | encrypted server + client | built-in demo key       | Fernet key. Must be identical on both ends.          |

Example (fixed port, local only):

```bash
CHAT_HOST=127.0.0.1 CHAT_PORT=9000 python3 server_without_encryption.py
CHAT_HOST=127.0.0.1 CHAT_PORT=9000 python3 client_without_encryption.py
```

Generate a real Fernet key for the encrypted variant:

```bash
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Set the result as `CHAT_KEY` on both the server and every client.

## Admin commands

Once logged in as `admin`, send these as chat messages:

- `/help admin` — list available commands
- `/kick <name>` — remove a user
- `/ban <name>` — ban a user (also kicks them)
- `/unban <name>` — lift a ban (encrypted variant only)
- `/info <name>` / `/info users` / `/info server` — connection info
- `/show users` — list active and banned users

## Known limitations

- **The encryption is a demo.** The default Fernet key is committed to this
  repo, so it only obfuscates traffic. Set your own `CHAT_KEY` (and keep it
  secret) for any real use. There is no TLS and no per-client key exchange.
- The admin password is a plaintext shared secret with no rate limiting.
- Nicknames are not enforced to be unique; duplicate nicknames can confuse
  the admin `/kick`, `/ban` and `/info` lookups (first match wins).
- No message history or persistence — messages exist only while relayed.
- Quitting a client with `bye`/Ctrl-C stops its threads, but the process may
  not exit until the blocking `input()` prompt is interrupted.
- ASCII-only messages.
