import asyncio
import ipaddress
import socket
from urllib.parse import urlparse

from app.config import get_settings

_BLOCKED_NETWORKS = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),  # CGNAT / shared address space
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),  # Link-local / AWS/GCP/Azure metadata
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("240.0.0.0/4"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("::/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("ff00::/8"),
)

_METADATA_HOSTS = {
    "metadata.google.internal",
    "metadata.goog",
    "metadata",
    "instance-data",
}


class SSRFBlockedError(ValueError):
    """Raised when a URL resolves to or targets a disallowed host or network."""


def _is_disallowed_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return True

    return any(ip in net for net in _BLOCKED_NETWORKS)


def validate_url_for_ssrf(
    url: str,
    *,
    allow_local_fixture: bool | None = None,
    allowed_fixture_hosts: set[str] | None = None,
) -> str:
    """Validate URL scheme, hostname, and DNS destinations against SSRF rules."""
    if not url or not isinstance(url, str):
        raise SSRFBlockedError("URL must be a non-empty string")

    parsed = urlparse(url.strip())
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"}:
        raise SSRFBlockedError(f"Unsupported URL scheme '{scheme}'; only http and https are allowed")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise SSRFBlockedError("URL must contain a valid hostname")

    if parsed.username or parsed.password:
        raise SSRFBlockedError("Embedded URL credentials are not permitted")

    if hostname in _METADATA_HOSTS:
        raise SSRFBlockedError(f"Host '{hostname}' is blocked as a cloud metadata endpoint")

    settings = get_settings()
    allow_local = (
        settings.allow_local_fixture_hosts
        if allow_local_fixture is None
        else allow_local_fixture
    )
    fixture_hosts = (
        settings.allowed_fixture_host_set
        if allowed_fixture_hosts is None
        else {h.lower() for h in allowed_fixture_hosts}
    )

    if allow_local and hostname in fixture_hosts:
        return url.strip()

    # Check literal IP first
    try:
        ipaddress.ip_address(hostname)
        if _is_disallowed_ip(hostname):
            raise SSRFBlockedError(
                f"Target IP '{hostname}' belongs to a blocked private/internal network"
            )
        return url.strip()
    except ValueError as exc:
        if isinstance(exc, SSRFBlockedError):
            raise

    # Resolve DNS destinations
    port = parsed.port or (443 if scheme == "https" else 80)
    try:
        addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SSRFBlockedError(f"DNS resolution failed for host '{hostname}': {exc}") from exc

    resolved_ips = {info[4][0] for info in addr_infos if info and info[4]}
    if not resolved_ips:
        raise SSRFBlockedError(f"Host '{hostname}' did not resolve to any IP address")

    for ip_str in resolved_ips:
        if _is_disallowed_ip(ip_str):
            raise SSRFBlockedError(
                f"Host '{hostname}' resolved to blocked private/internal IP '{ip_str}'"
            )

    return url.strip()


async def async_validate_url_for_ssrf(
    url: str,
    *,
    allow_local_fixture: bool | None = None,
    allowed_fixture_hosts: set[str] | None = None,
) -> str:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None,
        lambda: validate_url_for_ssrf(
            url,
            allow_local_fixture=allow_local_fixture,
            allowed_fixture_hosts=allowed_fixture_hosts,
        ),
    )
