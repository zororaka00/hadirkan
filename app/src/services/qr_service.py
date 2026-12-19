from io import BytesIO
from ipaddress import IPv4Address, IPv4Network

import segno


def lan_ip(value):
    ip = IPv4Address(value)
    if not any(
        ip in IPv4Network(network) for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    ):
        raise ValueError("Use a private LAN address")
    return str(ip)


def sticker(ip):
    output = BytesIO()
    segno.make_qr(f"http://{lan_ip(ip)}/", error="m").save(output, kind="svg", scale=8, border=4)
    return output.getvalue()
