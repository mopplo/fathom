import socket

from fathom.db.connection import _prefer_ipv4_dsn


def test_ipv4_literal_unchanged():
    dsn = "postgresql://u:p@1.2.3.4:5432/postgres"
    assert _prefer_ipv4_dsn(dsn) == dsn


def test_hostname_gets_hostaddr(monkeypatch):
    def fake_getaddrinfo(host, port, family, type):
        assert host == "db.example.supabase.co"
        return [(None, None, None, None, ("203.0.113.10", port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    dsn = "postgresql://postgres:secret@db.example.supabase.co:5432/postgres"
    out = _prefer_ipv4_dsn(dsn)
    assert "hostaddr=203.0.113.10" in out
    assert "host=db.example.supabase.co" in out
    assert "postgres:secret@db.example.supabase.co:5432" in out
