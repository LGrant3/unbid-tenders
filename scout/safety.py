"""Decides which web addresses may be opened or published. Everything the scanner reads is untrusted.

Council pages can contain any link, and any site can redirect. Without these checks a hostile page could steer
the scanner at a private address on the machine running it, or get a phishing link onto the public site.
"""

import ipaddress
import re
import socket
from functools import lru_cache
from urllib.parse import urlsplit

PRIVATE_SUFFIXES = (".local", ".localhost", ".internal", ".intranet", ".lan", ".home", ".corp", ".arpa")


HOST = re.compile(r"(?:[a-z0-9_](?:[a-z0-9_-]*[a-z0-9])?\.)+[a-z0-9-]+")
HIDDEN = re.compile(r"[\x00-\x1f\x7f\\]")


def host_of(url):
    try:
        return (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def is_public_https(url):
    """True for an ordinary https address: no logins, odd ports, raw IP addresses or private names."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    host = host_of(url)
    if parts.scheme != "https" or parts.username or parts.password or port not in (None, 443):
        return False
    # Plain letters, digits and hyphens only. Anything else could be read differently by the next program.
    if not HOST.fullmatch(host) or host.endswith(PRIVATE_SUFFIXES) or HIDDEN.search(url):
        return False
    # The last part of a real host name is never a number. This catches 127.0.0.1, 127.1 and 0x7f.1 alike.
    return not re.fullmatch(r"\d+|0x[0-9a-f]*", host.rsplit(".", 1)[-1])


@lru_cache(maxsize=4096)
def resolves_publicly(host):
    """False if a public-looking name points at a private address."""
    try:
        found = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return True  # can't be looked up from here (such as behind a proxy), so the connection decides
    return all(ipaddress.ip_address(item[4][0].split("%")[0]).is_global for item in found)


def is_safe(url):
    return is_public_https(url) and resolves_publicly(host_of(url))


def belongs_to(url, site):
    """True if url is on the given host or one of its subdomains."""
    host = host_of(url).removeprefix("www.")
    return bool(site) and (host == site or host.endswith("." + site))
