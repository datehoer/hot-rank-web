"""Read the current board first. After cutover use the unified inbox before frozen tables."""
import logging
import os
import re


_SOURCE = re.compile(r"[a-z0-9_]{1,63}")
_LATEST = """
    SELECT source, captured_at AS insert_time, payload::text AS data
    FROM rank_store.current_board
    WHERE source = ANY($1::text[])
      AND captured_at BETWEEN EXTRACT(EPOCH FROM NOW())::bigint - 5400
                          AND EXTRACT(EPOCH FROM NOW())::bigint
"""
_PRIMARY = """
    SELECT source, captured_at AS insert_time, payload::text AS data
    FROM rank_store.current_board
    WHERE source = ANY($1::text[])
      AND captured_at BETWEEN 0 AND EXTRACT(EPOCH FROM NOW())::bigint
"""


def primary_enabled():
    return os.getenv("HOTRANK_BOARD_PRIMARY") == "1"


def is_board_source(source):
    return isinstance(source, str) and source != "myblog" and _SOURCE.fullmatch(source) is not None


async def fetch_boards(conn, cards):
    primary = primary_enabled()
    if not primary and os.getenv("HOTRANK_READ_CURRENT") != "1":
        return {}
    sources = list(dict.fromkeys(
        card["tablename"] for card in cards
        if isinstance(card, dict) and is_board_source(card.get("tablename"))
    ))
    if not sources:
        return {}
    try:
        rows = await conn.fetch(_PRIMARY if primary else _LATEST, sources, timeout=3)
        return {row["source"]: row for row in rows}
    except Exception as exc:
        logging.warning("Current board lookup failed (%s), using fallback", type(exc).__name__)
        return {}


async def fetch_staged_boards(conn, source):
    if not is_board_source(source):
        raise ValueError("Invalid board source")
    if not primary_enabled():
        return []
    try:
        return await conn.fetch("""
            SELECT captured_at AS insert_time, payload::text AS data
            FROM rank_store.board_inbox
            WHERE source=$1 AND captured_at BETWEEN 0 AND EXTRACT(EPOCH FROM NOW())::bigint
            ORDER BY captured_at DESC, source_row_id DESC LIMIT 2
        """, source, timeout=1)
    except Exception as exc:
        logging.warning("Board inbox lookup failed (%s)", type(exc).__name__)
        return []


async def fetch_source_board(conn, source):
    if not is_board_source(source):
        raise ValueError("Invalid board source")
    if primary_enabled() and not await conn.fetchval(
        "SELECT to_regclass($1) IS NOT NULL", f'public."{source}"', timeout=1
    ):
        return None
    return await conn.fetchrow(
        f'SELECT data, insert_time FROM public."{source}" '
        "WHERE insert_time IS NOT NULL ORDER BY insert_time DESC, id DESC LIMIT 1"
    )
