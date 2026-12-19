import hmac
import struct

STEP = 30


def token_for_window(secret: str, window: int) -> str:
    digest = hmac.digest(secret.encode(), struct.pack(">Q", window), "sha256")
    offset = digest[-1] & 15
    number = int.from_bytes(digest[offset : offset + 4], "big") & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def verify(secret: str, token: str, epoch: int) -> int | None:
    window = epoch // STEP
    for candidate in (window, window - 1):
        if candidate >= 0 and hmac.compare_digest(token_for_window(secret, candidate), token):
            return candidate
    return None


def heartbeat_signature(secret, code, ip, epoch):
    payload = f"{code}\n{ip}\n{epoch}".encode()
    return hmac.digest(secret.encode(), payload, "sha256").hex()
