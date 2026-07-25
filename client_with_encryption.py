# Group Chat - Client (Fernet encryption)
# Requires: cryptography  (see requirements.txt)

import socket
import threading
import sys
import os
from cryptography.fernet import Fernet

# -----------------------------------------------------------------------
# Shared symmetric key. Must match the server's key. The default is a demo
# key committed to the repo (obfuscation only, NOT real confidentiality).
# Set CHAT_KEY on BOTH ends for anything beyond a local demo.

key = os.environ.get("CHAT_KEY", "rghg-eJVDepY3cZouOh0SWtHO8jeF1Kuq4ogA3hyfo7=").encode("ascii")
fernet = Fernet(key)


# -----------------------------------------------------------------------
# Framing helpers: TCP has no message boundaries, so every message is
# length-prefixed with a 4-byte big-endian header (must match the server).

send_lock = threading.Lock()


def _recv_exactly(sock, num_bytes):
    data = bytearray()
    while len(data) < num_bytes:
        chunk = sock.recv(num_bytes - len(data))
        if not chunk:
            raise ConnectionError("Connection closed by server")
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


def send_msg(sock, message):
    """Encrypt and send a message (str)."""
    _send_frame_raw(sock, fernet.encrypt(message.encode("ascii")))


def recv_msg(sock):
    """Receive and decrypt one message, returning a str."""
    return fernet.decrypt(recv_frame(sock)).decode("ascii")


# -----------------------------------------------------------------------
# Connection details (CHAT_HOST / CHAT_PORT env vars override the prompts)

nickname = input("[*] Enter your nickname: ")

password = None
if nickname.lower() == "admin":
    password = input("[*] Enter admin password: ")

server_ip = os.environ.get("CHAT_HOST") or input("[*] Enter IP address of the server: ")
server_port = int(os.environ.get("CHAT_PORT") or input("[*] Enter port of the server: "))


client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
try:
    client.connect((server_ip, server_port))
except Exception as e:
    print(f"[!] Unable to connect to the server: {e}")
    sys.exit(1)


# -----------------------------------------------------------------------

def get_Host_name_IP():
    try:
        host_name = socket.gethostname()
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(('10.255.255.255', 1))
        host_ip = probe.getsockname()[0]
        probe.close()
        print("[-] Hostname:", host_name)
        print("[-] IP:", host_ip)
    except Exception as e:
        print(f"[!] Unable to get Hostname and IP: {e}")


# -----------------------------------------------------------------------

def handle_rece_msg(client: socket.socket):
    while True:
        try:
            message = recv_msg(client)

            if message == "NICK":
                send_msg(client, nickname)
                admin_message = recv_msg(client)

                if admin_message == 'PASS':
                    send_msg(client, password or "")
                    if recv_msg(client) == "REFUSE":
                        print("[!] Connection Refused!: Wrong Password")
                        close_connection()
                        break
                elif admin_message:
                    print(admin_message)

            elif message == f"[!] Admin removed {nickname}":
                print(message)
                close_connection()
                break

            else:
                print(message)

        except (Exception, KeyboardInterrupt) as e:
            print(f"[!] Error handling message from server: {e}")
            close_connection()
            break


# -----------------------------------------------------------------------

def handle_sent_msg(client: socket.socket):
    while True:
        try:
            x = input("")
            message = f'{nickname}: {x}'

            if x.lower() == "bye":
                send_msg(client, message)
                client.close()
                sys.exit("Bye")
            else:
                send_msg(client, message)

        except (Exception, KeyboardInterrupt) as e:
            print(f"[!] Error sending message: {e}")
            close_connection()
            break


# -----------------------------------------------------------------------

def close_connection():
    try:
        send_msg(client, f'{nickname}: bye')
    except Exception:
        pass
    try:
        client.close()
    except Exception:
        pass
    sys.exit("Bye")


# -----------------------------------------------------------------------

def client_thread():
    send = threading.Thread(target=handle_sent_msg, args=(client,))
    rece = threading.Thread(target=handle_rece_msg, args=(client,))
    send.start()
    rece.start()
    send.join()
    rece.join()


# -----------------------------------------------------------------------

if __name__ == "__main__":
    try:
        get_Host_name_IP()
        print("[$] Chat started")
        client_thread()
    except (Exception, KeyboardInterrupt) as e:
        print(f"[!] Error: {e}")
        close_connection()
