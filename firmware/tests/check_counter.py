"""Check the local HTTP contract on a provisioned counter without recording attendance."""

import argparse
import json
import re
from http.client import HTTPConnection
from ipaddress import IPv4Address
from time import perf_counter

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("ip", type=IPv4Address)
parser.add_argument("origin", help="Expected HTTPS origin")
args = parser.parse_args()
if not args.ip.is_private or not args.origin.startswith("https://"):
    parser.error("Provide the private counter address and an HTTPS origin")


def fetch(path):
    conn = HTTPConnection(str(args.ip), timeout=5)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        return response.status, response.headers, response.read()
    finally:
        conn.close()


code, _, data = fetch("/health")
assert code == 200
health = json.loads(data)
assert health["device_code"] and health["local_ip"] == str(args.ip)
assert health["ntp_synced"] and health["uptime_sec"] >= 0
start = perf_counter()
code, headers, _ = fetch("/")
assert code == 302
assert re.fullmatch(
    re.escape(args.origin.rstrip("/")) + r"/scan\?d=" + re.escape(health["device_code"])
    + r"&w=\d+&n=[a-f0-9]{32}&s=[a-f0-9]{64}", headers["Location"]
)
assert fetch("/")[1]["Location"] != headers["Location"]
assert headers["Cache-Control"] == "no-store, no-cache, must-revalidate, max-age=0"
assert headers["Pragma"] == "no-cache" and headers["Expires"] == "0"
print(
    f"Health and redirect passed. LAN round trip: {(perf_counter() - start) * 1000:.1f} ms"
)
