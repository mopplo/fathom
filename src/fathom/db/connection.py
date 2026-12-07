from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from fathom.core.config import Settings, get_settings


def connect(settings: Settings | None = None) -> psycopg.Connection:
    cfg = settings or get_settings()
    return psycopg.connect(cfg.database_url, row_factory=dict_row)


@contextmanager
def connection(settings: Settings | None = None) -> Iterator[psycopg.Connection]:
    conn = connect(settings)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
