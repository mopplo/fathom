from __future__ import annotations

import socket
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import quote, unquote, urlparse, urlunparse

import psycopg
from psycopg.rows import dict_row

from fathom.core.config import Settings, get_settings


def _prefer_ipv4_dsn(dsn: str) -> str:
    """Rewrite DSN host to an IPv4 hostaddr when possible.

    GitHub-hosted runners often resolve Supabase direct hosts to IPv6 first and
    then fail with "Network is unreachable". Preferring IPv4 (or using the
    Supabase pooler URL) avoids that.
    """
    if "://" not in dsn:
        return dsn
    parsed = urlparse(dsn)
    host = parsed.hostname
    if not host:
        return dsn
    # Already an IPv4 literal
    try:
        socket.inet_pton(socket.AF_INET, host)
        return dsn
    except OSError:
        pass

    try:
        infos = socket.getaddrinfo(host, parsed.port or 5432, socket.AF_INET, socket.SOCK_STREAM)
    except socket.gaierror:
        return dsn
    if not infos:
        return dsn
    ipv4 = infos[0][4][0]

    user = unquote(parsed.username) if parsed.username else None
    password = unquote(parsed.password) if parsed.password else None
    auth = ""
    if user is not None:
        auth = quote(user, safe="")
        if password is not None:
            auth += f":{quote(password, safe='')}"
        auth += "@"

    # Keep original hostname for TLS SNI / pg host verification via query param.
    query = parsed.query
    extras = [f"hostaddr={ipv4}"]
    if "host=" not in query:
        extras.append(f"host={host}")
    if query:
        query = f"{query}&{'&'.join(extras)}"
    else:
        query = "&".join(extras)

    netloc = f"{auth}{host}"
    if parsed.port:
        netloc += f":{parsed.port}"
    return urlunparse(
        (parsed.scheme, netloc, parsed.path, parsed.params, query, parsed.fragment)
    )


def connect(
    settings: Settings | None = None, *, autocommit: bool = False
) -> psycopg.Connection:
    cfg = settings or get_settings()
    dsn = _prefer_ipv4_dsn(cfg.database_url)
    return psycopg.connect(dsn, row_factory=dict_row, autocommit=autocommit)


@contextmanager
def connection(
    settings: Settings | None = None, *, autocommit: bool = False
) -> Iterator[psycopg.Connection]:
    conn = connect(settings, autocommit=autocommit)
    try:
        yield conn
        if not autocommit:
            conn.commit()
    except Exception:
        if not autocommit:
            conn.rollback()
        raise
    finally:
        conn.close()
