"""Per worker limits. Only a configured proxy may supply the original address."""

from collections import OrderedDict
from ipaddress import ip_address, ip_network
from time import monotonic

from config import settings

buckets = OrderedDict()


def allow(request):
    path = request.url.path
    if path == "/api/devices/heartbeat":
        group, maximum = "device", 180
    elif path == "/scan":
        group, maximum = "scan", 240
    elif path == "/api/setup":
        group, maximum = "setup", 20
    elif path in ("/api/auth/logout", "/api/auth/session"):
        group, maximum = "session", 180
    elif path.startswith("/api/auth/employee/passkey/"):
        group, maximum = "passkey", 240
    elif path.startswith("/api/auth/") or path == "/api/admin/account":
        group, maximum = "auth", 60
    else:
        return True
    peer = request.ip_addr or "unknown"
    try:
        address = ip_address(peer)
        trusted = [ip_network(n) for n in settings().trusted_proxies.split()]
        if any(address in net for net in trusted):
            # Proxy must overwrite X-Real-IP, never append client input.
            address = ip_address(request.headers.get("x-real-ip") or peer)
        peer = str(address)
    except ValueError:
        pass
    key = (group, peer)
    now = monotonic()
    start, count = buckets.pop(key, (now, 0))
    if now - start >= 60:
        start, count = now, 0
    buckets[key] = (start, count + 1)
    if len(buckets) > 16384:
        buckets.popitem(last=False)
    return count < maximum
