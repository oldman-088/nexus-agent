"""A "local" Ollama address must be on this machine. Decided from the text of the URL alone.

No name is ever looked up: a DNS answer can differ between the check and the request (rebinding). So only a literal
loopback address is accepted (127.0.0.0/8 or ::1), plus the one name ``localhost``, which is connected to as
127.0.0.1 without asking any resolver. A remote address is refused, never replaced by a local one."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

# host, then an optional port: nothing else may appear where the address goes
_AUTHORITY = re.compile(r"(?:\[(?P<v6>[0-9A-Fa-f:.]+)\]|(?P<host>[A-Za-z0-9.\-]+))(?::(?P<port>[0-9]{1,5}))?")
_PATH = re.compile(r"[A-Za-z0-9._~\-/]*")


class NotLocal(ValueError):
    pass


def loopback_url(value: str) -> str:
    """The address to connect to for ``value``; ``NotLocal`` (with the reason) if it is not a plain local URL."""
    url = value.strip()
    if not url or not url.isascii() or any(c <= " " or c in "\\\x7f" for c in url):
        raise NotLocal("The address is empty or contains characters that are not allowed.")
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise NotLocal("The address is not a valid URL.") from exc
    if parts.scheme not in ("http", "https"):
        raise NotLocal("The address must start with http:// or https://.")
    if "@" in parts.netloc:
        raise NotLocal("The address must not contain a user name or password.")
    if "?" in url or "#" in url or not _PATH.fullmatch(parts.path):
        raise NotLocal("The address must not contain a query, a fragment or unusual characters.")
    found = _AUTHORITY.fullmatch(parts.netloc)
    if not found:
        raise NotLocal("The address has no valid host and port.")
    port = found["port"]
    if port is not None and not 0 < int(port) < 65536:
        raise NotLocal("The port is out of range.")
    host = found["v6"] or found["host"]
    if found["v6"] is None and host.lower() == "localhost":
        host = "127.0.0.1"
    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise NotLocal("A local connection needs localhost, 127.0.0.1 or [::1], not another name.") from exc
    # brackets are for IPv6 only; an IPv4 address written as IPv6 (::ffff:...) is not accepted
    local = address == ipaddress.IPv6Address("::1") if found["v6"] else address.version == 4 and address.is_loopback
    if not local:
        raise NotLocal("A local connection can only use this computer (localhost, 127.0.0.1 or [::1]).")
    netloc = f"[{address}]" if found["v6"] else str(address)
    return f"{parts.scheme}://{netloc}{f':{port}' if port else ''}{parts.path.rstrip('/')}"
