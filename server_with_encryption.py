# Group Chat - Server (Fernet encryption)
# Requires: cryptography  (see requirements.txt)

import socket
import threading
import os
from cryptography.fernet import Fernet

# -----------------------------------------------------------------------
# Shared state

clients = []       # list of connected client sockets
nicknames = []     # parallel list of nicknames (same index as clients)
ban_users = []     # banned nicknames
admins = set()     # sockets that have authenticated as admin

lock = threading.Lock()       # protects the shared lists above
send_lock = threading.Lock()  # serializes writes so frames never interleave

commands = ["/help", "/kick", "/ban", "/info", "/show", "/unban"]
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
/unban name
/info name
/info users
/info server
/show name
/show users
"""


# -----------------------------------------------------------------------
# Cryptography: Encryption and Decryption
#
# NOTE: this is a shared symmetric key. Client and server must use the SAME
# key. The default below is a demo key committed to the repo, so it provides
# obfuscation, NOT real confidentiality. Set CHAT_KEY on BOTH ends (generate
# one with `Fernet.generate_key()`) for anything beyond a local demo.

key = os.environ.get("CHAT_KEY", "rghg-eJVDepY3cZouOh0SWtHO8jeF1Kuq4ogA3hyfo7=").encode("ascii")
fernet = Fernet(key)


# -----------------------------------------------------------------------
# Framing helpers
#
# TCP is a byte stream with no message boundaries, so every message is
# length-prefixed with a 4-byte big-endian header. This prevents partial
# reads and merged messages from a naive recv(1024).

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


def _send_frame_raw(sock, payload):
    frame = len(payload).to_bytes(4, "big") + payload
    with send_lock:
        sock.sendall(frame)


def send_msg_client(client, message):
    """Encrypt and send a single message (str) to one client."""
    _send_frame_raw(client, fernet.encrypt(message.encode("ascii")))


def recv_msg(sock):
    """Receive and decrypt one message, returning a str."""
    return fernet.decrypt(recv_frame(sock)).decode("ascii")


# -----------------------------------------------------------------------
# Setup a connection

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


def server_details():
    global host_name, host_ip, server_info
    try:
        host_name = socket.gethostname()
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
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

def Remove(client):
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
        broadcast(f"[!] {nickname} left", client)
        print(f"[!] {nickname} left the group! ")


# -----------------------------------------------------------------------
# Broadcasting messages

def broadcast(message: str, client: socket.socket):
    with lock:
        recipients = [c for c in clients if c != client]
    for client_conn in recipients:
        try:
            send_msg_client(client_conn, message)
        except Exception as e:
            print(f"Error broadcasting message: {e}")
            Remove(client_conn)


# -----------------------------------------------------------------------
# Handle users' messages

def _is_leave_command(cmd):
    # Messages arrive as "nick: text". The client only leaves on an exact
    # "bye" (see the client's `x.lower() == 'bye'`), so match that contract
    # exactly here. A substring test would disconnect ordinary messages like
    # "goodbye everyone" while the client's send loop kept running.
    body = cmd.split(": ", 1)[1] if ": " in cmd else cmd
    return body.lower() == "bye"


def handle_clients_messages(client):
    nickname_admin = "admin"
    while True:
        try:
            message = recv_msg(client)
            cmd = message

            if nickname_admin in cmd and client in admins:
                if cmd[len(nickname_admin) + 2:].startswith("/"):
                    for command in commands:
                        if cmd[len(nickname_admin) + 2:].startswith(command):
                            cmd_admin = cmd.split()
                            if len(cmd_admin) >= 3:
                                admin(client, cmd_admin[1], cmd_admin[2])
                            else:
                                send_msg_client(client, "[!] Invalid command. Usage: /cmd name")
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

def user_management():
    while True:
        client, address = server.accept()
        print("[$] Accepted connection from: %s:%d" % (address[0], address[1]))

        try:
            send_msg_client(client, "NICK")
            nickname = recv_msg(client)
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
            broadcast(f"[$] {nickname} has joined the group", client)
            send_msg_client(client, "[$] Connected to the server ")
            thread = threading.Thread(target=handle_clients_messages, args=(client,), daemon=True)
            thread.start()
            ban_checker(address, nickname)


# -----------------------------------------------------------------------
# Handle Admin login

def admin_login(client, address, nickname):
    try:
        send_msg_client(client, 'PASS')
        password = recv_msg(client)
    except Exception as e:
        print(f"[!] Admin handshake failed: {e}")
        try:
            client.close()
        except Exception:
            pass
        return

    admin_password = os.environ.get("ADMIN_PASSWORD", "adminpass")

    if password == admin_password:
        with lock:
            clients.append(client)
            nicknames.append(nickname)
            admins.add(client)
        print("[-] Nickname of the user %s:%d" % (address[0], address[1]), f"is {nickname}")
        send_msg_client(client, "OK")
        broadcast(f"[$] {nickname} has joined the group", client)
        send_msg_client(client, "[$] Connected to the server ")
        send_msg_client(client, cmd_command)
        thread = threading.Thread(target=handle_clients_messages, args=(client,), daemon=True)
        thread.start()
    else:
        print(f"[!] Warning: Connection refused for {address[0]}:{address[1]} due to wrong password.")
        print(f"[!] Warning: Someone attempted to login as admin")
        try:
            send_msg_client(client, "REFUSE")
        except Exception:
            pass
        client.close()


# -----------------------------------------------------------------------
# Admin commands

def admin(client, message_cmd, name):
    for command in commands:
        if message_cmd == command:
            if message_cmd == "/help" and name.lower() == "admin":
                send_msg_client(client, cmd_command)
            elif message_cmd == "/kick":
                admin_kick(client, name)
            elif message_cmd == "/info":
                admin_info(client, name)
            elif message_cmd == "/ban":
                admin_ban(client, name)
            elif message_cmd == "/unban":
                admin_unban(client, name)
            elif message_cmd == "/show":
                admin_show(client, name)


# -----------------------------------------------------------------------
# Information of user

def admin_info(client, name_info):
    if name_info.lower() == "server":
        send_msg_client(client, server_info)
    elif name_info in nicknames:
        with lock:
            info_user = clients[nicknames.index(name_info)] if name_info in nicknames else None
        send_msg_client(client, f"[-] Info of {name_info}\n{info_user}")
    elif name_info.lower() == "users":
        with lock:
            pairs = list(zip(nicknames, clients))
        for name, info_user in pairs:
            send_msg_client(client, f"[-] Info of {name}\n{info_user}\n")
    else:
        send_msg_client(client, f"[!] User not found. {name_info}")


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
            send_msg_client(remove_user, msg_k)
        except Exception:
            pass
        try:
            remove_user.close()
        except Exception:
            pass
        send_msg_client(client, f"[!] You removed {name}")
        print(msg_k)
        broadcast(msg_k, client)
    else:
        send_msg_client(client, f"[!] User not found: {name}")


# -----------------------------------------------------------------------
# Ban user

def admin_ban(client, name):
    if name in ban_users:
        send_msg_client(client, f"[!] {name} already banned")
        return

    with lock:
        ban_users.append(name)
    admin_kick(client, name)
    send_msg_client(client, f"[!] You banned {name}")
    print(f"[!] Admin banned {name}")
    broadcast(f"[!] Admin banned {name}", client)


# -----------------------------------------------------------------------
# Unban user

def admin_unban(client, name):
    with lock:
        was_banned = name in ban_users
        if was_banned:
            ban_users.remove(name)
    if was_banned:
        send_msg_client(client, f"[!] You unbanned {name}")
        broadcast(f"[!] Admin unbanned {name}", client)
    else:
        send_msg_client(client, f"[!] {name} not found")


# -----------------------------------------------------------------------
# View the status of a user

def admin_show(client, name):
    if name == "users":
        send_msg_client(client, "[-] Available users: \n")
        with lock:
            active = list(nicknames)
            banned = list(ban_users)
        for i in active:
            send_msg_client(client, f"-> {i} : Active\n")
        for i in banned:
            send_msg_client(client, f"-> {i} : Banned\n")
    elif name in nicknames:
        send_msg_client(client, "[-] User is active")


# -----------------------------------------------------------------------
# Check if the user is banned or not

def ban_checker(address, name):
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
