# Group Chat - Server (no encryption)
# Standard library only.

import socket
import threading
import os

# -----------------------------------------------------------------------
# Shared state

clients = []       # list of connected client sockets
nicknames = []     # parallel list of nicknames (same index as clients)
ban_users = []     # banned nicknames
admins = set()     # sockets that have authenticated as admin

# A single lock protects the shared lists above from concurrent access by
# the per-client handler threads. A separate lock serializes writes on the
# wire so length-prefixed frames from different threads never interleave.
lock = threading.Lock()
send_lock = threading.Lock()

commands = ["/help", "/kick", "/ban", "/info", "/show"]
cmd_command = """

*--------------------------------------------------------------------*
| Commands | What is for                                             |
*--------------------------------------------------------------------*
| /help    | Provides information on available commands              |
|--------------------------------------------------------------------|
| /kick    | Kicks a user out of the chat room                       |
|--------------------------------------------------------------------|
| /ban     | Bans a user from the chat room                          |
|--------------------------------------------------------------------|
| /info    | Provides information on the server and chat room        |
|--------------------------------------------------------------------|
| /show    | Shows a list of all users currently in the chat room    |
*--------------------------------------------------------------------*

How to use commands:

/help admin
/kick name
/ban name
/info user
/info users
/info server
/show user
/show users
"""


# -----------------------------------------------------------------------
# Framing helpers
#
# TCP is a byte stream with no message boundaries. A naive recv(1024) may
# return a partial message, or several messages joined together. Every
# message is therefore length-prefixed with a 4-byte big-endian header so
# both ends can reassemble exact message boundaries.

def _recv_exactly(sock, num_bytes):
    data = bytearray()
    while len(data) < num_bytes:
        chunk = sock.recv(num_bytes - len(data))
        if not chunk:
            raise ConnectionError("Connection closed by peer")
        data.extend(chunk)
    return bytes(data)


def recv_frame(sock):
    header = _recv_exactly(sock, 4)
    length = int.from_bytes(header, "big")
    return _recv_exactly(sock, length)


def send_frame(sock, payload):
    """Send a length-prefixed message. `payload` must be bytes."""
    frame = len(payload).to_bytes(4, "big") + payload
    with send_lock:
        sock.sendall(frame)


# -----------------------------------------------------------------------
# Setup a connection
#
# Host defaults to "" (all interfaces) so LAN clients can connect; override
# with CHAT_HOST (e.g. "127.0.0.1" to restrict to localhost). Port is auto
# selected unless CHAT_PORT is set.

server_ip = os.environ.get("CHAT_HOST", "")


def check_for_port(p1, p2):
    for port in range(p1, p2 + 1):
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.settimeout(1)
        try:
            result = probe.connect_ex(('localhost', port))
        finally:
            probe.close()
        if result != 0:
            return port
    raise Exception("[!] Couldn't find open port")


_env_port = os.environ.get("CHAT_PORT")
server_port = int(_env_port) if _env_port else check_for_port(8000, 65535)


server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind((server_ip, server_port))
server.listen()


if len(server_ip) >= 1:
    xserver = f"[*] Server is running!, listening on, {server_ip}:{server_port}"
else:
    server_ip = socket.gethostbyname(socket.gethostname())
    xserver = f"[*] Server is running!, listening on, {server_ip}:{server_port}"


# -----------------------------------------------------------------------
# Server details

host_name = ""
host_ip = ""
server_info = ""


def server_details() -> None:
    global host_name, host_ip, server_info
    try:
        host_name = socket.gethostname()
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Determine the outbound local IP without actually sending anything.
        probe.connect(('10.255.255.255', 1))
        host_ip = probe.getsockname()[0]
        probe.close()
        server_info = f"""--------------------------------------------------------------------
{xserver}
[-] Hostname: {host_name}
[-] IP: {host_ip}
[-] Port: {server_port}
[-] Share IP and port with the client
-------------------------------------------------------------------- """
        print(server_info)
    except Exception:
        print("[*] Unable to get Hostname and IP")


# -----------------------------------------------------------------------
# Disconnect users

def Remove(client) -> None:
    with lock:
        if client in clients:
            idx = clients.index(client)
            nickname = nicknames[idx]
            clients.pop(idx)
            nicknames.pop(idx)
            admins.discard(client)
        else:
            nickname = None

    try:
        client.close()
    except Exception:
        pass

    if nickname is not None:
        broadcast(f"[!] {nickname} left".encode("ascii"), client)
        print(f"[!] {nickname} left the group! ")


# -----------------------------------------------------------------------
# Broadcasting messages

def broadcast(message: bytes, client: socket.socket) -> None:
    # Snapshot the recipient list so the send loop is not affected by other
    # threads mutating `clients` (and so Remove() can be called safely).
    with lock:
        recipients = [c for c in clients if c != client]
    for client_conn in recipients:
        try:
            send_frame(client_conn, message)
        except Exception as e:
            print(f"Error broadcasting message: {e}")
            Remove(client_conn)


# -----------------------------------------------------------------------
# Handle users' messages

def _is_leave_command(cmd) -> bool:
    # Messages arrive as "nick: text". The client only leaves on an exact
    # "bye" (see the client's `x.lower() == 'bye'`), so match that contract
    # exactly here. A substring test would disconnect ordinary messages like
    # "goodbye everyone" while the client's send loop kept running.
    body = cmd.split(": ", 1)[1] if ": " in cmd else cmd
    return body.lower() == "bye"


def handle_clients_messages(client) -> None:
    nickname_admin = "admin"
    while True:
        try:
            message = recv_frame(client)          # bytes
            cmd = message.decode("ascii")

            if nickname_admin in cmd and client in admins:
                if cmd[len(nickname_admin) + 2:].startswith("/"):
                    for command in commands:
                        if cmd[len(nickname_admin) + 2:].startswith(command):
                            cmd_admin = cmd.split()
                            if len(cmd_admin) >= 3:
                                admin(client, cmd_admin[1], cmd_admin[2])
                            else:
                                send_frame(client, "[!] Invalid command. Usage: /cmd name".encode("ascii"))
                            break
                elif _is_leave_command(cmd):
                    Remove(client)
                    break
                else:
                    broadcast(message, client)

            elif _is_leave_command(cmd):
                Remove(client)
                break

            else:
                broadcast(message, client)

        except (Exception, KeyboardInterrupt) as e:
            print(f"Error from handle_clients_messages: {e}")
            Remove(client)
            break


# -----------------------------------------------------------------------
# Handle users' connections

def user_management() -> None:
    while True:
        client, address = server.accept()
        print("[$] Accepted connection from: %s:%d" % (address[0], address[1]))

        try:
            send_frame(client, "NICK".encode("ascii"))
            nickname = recv_frame(client).decode("ascii")
        except Exception as e:
            print(f"[!] Handshake failed with {address[0]}:{address[1]}: {e}")
            try:
                client.close()
            except Exception:
                pass
            continue

        # Check for admin
        if nickname.lower() == "admin":
            admin_login(client, address, nickname)

        elif nickname in ban_users:
            # Reject a banned user up front. Adding it to the shared lists or
            # starting its handler thread first would make it a live, message-
            # receiving participant for the window before ban_checker removed
            # it, and expose a soon-to-be-closed socket to concurrent
            # broadcast() calls.
            print(f"[!] Warning: a banned user tried to connect to the server - {nickname}")
            print("[!] Warning: connection from: %s:%d" % (address[0], address[1]))
            print(f"[!] Removed")
            try:
                client.close()
            except Exception:
                pass

        else:
            with lock:
                clients.append(client)
                nicknames.append(nickname)
            print("[-] Nickname of the user %s:%d" % (address[0], address[1]), f"is {nickname}")
            broadcast(f"[$] {nickname} has joined the group".encode("ascii"), client)
            send_frame(client, "[$] Connected to the server ".encode("ascii"))
            thread = threading.Thread(target=handle_clients_messages, args=(client,), daemon=True)
            thread.start()
            ban_checker(client, address, nickname)


# -----------------------------------------------------------------------
# Handle Admin login

def admin_login(client, address, nickname) -> None:
    try:
        send_frame(client, 'PASS'.encode("ascii"))
        password = recv_frame(client).decode("ascii")
    except Exception as e:
        print(f"[!] Admin handshake failed: {e}")
        try:
            client.close()
        except Exception:
            pass
        return

    # Admin password. Override the default with the ADMIN_PASSWORD env var.
    admin_password = os.environ.get("ADMIN_PASSWORD", "adminpass")

    if password == admin_password:
        with lock:
            clients.append(client)
            nicknames.append(nickname)
            admins.add(client)
        print("[-] Nickname of the user %s:%d" % (address[0], address[1]), f"is {nickname}")
        # Tell the client the handshake succeeded (it expects one status token).
        send_frame(client, "OK".encode("ascii"))
        broadcast(f"[$] {nickname} has joined the group".encode("ascii"), client)
        send_frame(client, "[$] Connected to the server ".encode("ascii"))
        send_frame(client, cmd_command.encode("ascii"))
        thread = threading.Thread(target=handle_clients_messages, args=(client,), daemon=True)
        thread.start()
    else:
        print(f"[!] Warning: Connection refused for {address[0]}:{address[1]} due to wrong password.")
        print(f"[!] Warning: Someone attempted to login as admin")
        try:
            send_frame(client, "REFUSE".encode("ascii"))
        except Exception:
            pass
        client.close()


# -----------------------------------------------------------------------
# Admin commands

def admin(client, message_cmd, name):
    for command in commands:
        if message_cmd == command:
            if message_cmd == "/help" and name.lower() == "admin":
                send_frame(client, cmd_command.encode("ascii"))
            elif message_cmd == "/kick":
                admin_kick(client, name)
            elif message_cmd == "/info":
                admin_info(client, name)
            elif message_cmd == "/ban":
                admin_ban(client, name)
            elif message_cmd == "/show":
                admin_show(client, name)


# -----------------------------------------------------------------------
# Information of user

def admin_info(client, name_info):
    if name_info.lower() == "server":
        send_frame(client, server_info.encode("ascii"))
    elif name_info in nicknames:
        with lock:
            info_user = clients[nicknames.index(name_info)] if name_info in nicknames else None
        inf_msg = f"[-] Info of {name_info}\n{info_user}"
        send_frame(client, inf_msg.encode("ascii"))
    elif name_info.lower() == "users":
        with lock:
            pairs = list(zip(nicknames, clients))
        for name, info_user in pairs:
            inf_msg = f"[-] Info of {name}\n{info_user}\n"
            send_frame(client, inf_msg.encode("ascii"))
    else:
        send_frame(client, f"[!] User not found. {name_info}".encode("ascii"))


# -----------------------------------------------------------------------
# Kick user

def admin_kick(client, name):
    with lock:
        if name in nicknames:
            idx = nicknames.index(name)
            remove_user = clients.pop(idx)
            nicknames.pop(idx)
            admins.discard(remove_user)
        else:
            remove_user = None

    if remove_user is not None:
        msg_k = f"[!] Admin removed {name}"
        # Notify the victim on its own socket BEFORE closing it. Once popped
        # from `clients`, broadcast() can no longer reach it, so this direct
        # send is what makes the client's "you were kicked" handler fire.
        try:
            send_frame(remove_user, msg_k.encode("ascii"))
        except Exception:
            pass
        try:
            remove_user.close()
        except Exception:
            pass
        send_frame(client, f"[!] You removed {name}".encode("ascii"))
        print(msg_k)
        broadcast(msg_k.encode("ascii"), client)
    else:
        send_frame(client, f"[!] User not found: {name}".encode("ascii"))


# -----------------------------------------------------------------------
# Ban user

def admin_ban(client, name):
    if name in ban_users:
        send_frame(client, f"[!] {name} already banned".encode("ascii"))
        return

    with lock:
        ban_users.append(name)
    admin_kick(client, name)
    send_frame(client, f"[!] You banned {name}".encode("ascii"))
    print(f"[!] Admin banned {name}")
    broadcast(f"[!] Admin banned {name}".encode("ascii"), client)


# -----------------------------------------------------------------------
# View the status of a user

def admin_show(client, name):
    if name == "users":
        send_frame(client, "[-] Available users: \n".encode("ascii"))
        with lock:
            active = list(nicknames)
            banned = list(ban_users)
        for i in active:
            send_frame(client, f"-> {i} : Active\n".encode("ascii"))
        for i in banned:
            send_frame(client, f"-> {i} : Banned\n".encode("ascii"))
    elif name in nicknames:
        send_frame(client, "[-] User is active".encode("ascii"))


# -----------------------------------------------------------------------
# Check if the user is banned or not

def ban_checker(client, address, name):
    if name in ban_users:
        with lock:
            if name in nicknames:
                idx = nicknames.index(name)
                remove_user = clients.pop(idx)
                nicknames.pop(idx)
                admins.discard(remove_user)
            else:
                remove_user = None
        if remove_user is not None:
            try:
                remove_user.close()
            except Exception:
                pass
        print(f"[!] Warning: a banned user tried to connect to the server - {name}")
        print("[!] Warning: connection from: %s:%d" % (address[0], address[1]))
        print(f"[!] Removed")


# -----------------------------------------------------------------------

if __name__ == "__main__":
    server_details()
    try:
        user_management()
    except KeyboardInterrupt:
        print("\n[*] Server shutting down")
    finally:
        server.close()
