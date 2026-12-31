"""Soonest cookie expiry for the profile table.

T-022 renders a health column whose rules already understand ``expiresAt``, but
nothing ever supplied that field, so every row read as "unknown". This module
reads the soonest-expiring non-session cookie out of the profile's own cookie
database - the one whose expiry invalidates the login first - and hands the
table an ``expiresAt`` it can count down.

It deliberately does not open the network. A probe (status code, final URL,
login-page markers) needs to know which site to visit, which a profile record
does not carry, so that half of the section stays null and the column keeps
saying it was not probed.

Reading is best effort. A profile that has never launched has no database, a
database being written by a live browser still answers read-only queries, and
anything stranger degrades to "unknown" rather than breaking the profile list.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Union

from . import chromium, cookies, engines
from .profiles import ProfileRecord
from .protocol import SidecarError

# Re-reading a cookie database on every list refresh would put file I/O in the
# path of a table redraw. A database only changes when a browser writes to it,
# so its modification stamp is a sound cache key.
_CACHE: dict[tuple[str, int, int], Optional[str]] = {}
_CACHE_LIMIT = 256
_CACHE_LOCK = threading.Lock()

_EXPIRY_COLUMNS = frozenset({"expiry", "expires_utc"})


def _iso_from_unix(value: Union[int, float]) -> str:
    return datetime.fromtimestamp(value, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _firefox_profile_dir(store_root: Union[str, Path], profile: ProfileRecord) -> Optional[Path]:
    """Resolve the Firefox profile directory, refusing anything that escapes the root."""
    relative = profile.storage.profileDir
    if not chromium._is_safe_relative_posix_path(relative):
        return None
    root = Path(store_root).resolve()
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate


def _cookie_db_path(store_root: Union[str, Path], profile: ProfileRecord) -> Optional[Path]:
    """The cookie database a profile would have, whichever engine owns it."""
    if profile.engine == engines.ENGINE_FIREFOX:
        base = _firefox_profile_dir(store_root, profile)
        if base is None:
            return None
        for name in engines.FIREFOX_COOKIE_CANDIDATES:
            candidate = base / name
            if candidate.is_file():
                return candidate
        return None
    return cookies._resolve_cookie_db_path(store_root, profile, for_write=False)


def _soonest_expiry(db_path: Path, column: str) -> Optional[str]:
    """The earliest expiry in the database, as an ISO timestamp.

    ``MIN`` over the expiry column is one indexed scan; parsing every row would
    copy values this feature never shows.
    """
    # The column name is interpolated into SQL, so refuse anything but the two
    # names this module itself chooses.
    if column not in _EXPIRY_COLUMNS:
        return None
    try:
        # Share the percent-encoded read-only URI builder so '#' and '%' in
        # store roots cannot disable mode=ro or redirect the connection.
        connection = cookies._connect_cookie_db(db_path, read_only=True)
    except sqlite3.Error:
        return None
    try:
        row = connection.execute(
            f"SELECT MIN({column}) FROM cookies WHERE {column} > 0"
        ).fetchone()
    except sqlite3.Error:
        return None
    finally:
        connection.close()
    if row is None or row[0] is None:
        return None
    try:
        stamp = int(row[0])
    except (TypeError, ValueError, OverflowError):
        return None
    if column == "expires_utc":
        unix = cookies.chrome_time_to_unix(stamp)
        if unix is None:
            return None
        stamp = unix
    try:
        return _iso_from_unix(stamp)
    except (OverflowError, OSError, ValueError):
        # A corrupted row can hold a timestamp no calendar can represent.
        return None


def earliest_expiry(store_root: Union[str, Path], profile: ProfileRecord) -> Optional[str]:
    """ISO timestamp of the soonest-expiring cookie, or None when unknown."""
    try:
        db_path = _cookie_db_path(store_root, profile)
    except SidecarError:
        # A locked vault or an unreadable store must not take the profile list
        # down with it; this column is optional data.
        return None
    if db_path is None:
        return None
    try:
        stat = db_path.stat()
    except OSError:
        return None
    key = (str(db_path), stat.st_mtime_ns, stat.st_size)
    with _CACHE_LOCK:
        if key in _CACHE:
            return _CACHE[key]
    column = "expiry" if profile.engine == engines.ENGINE_FIREFOX else "expires_utc"
    value = _soonest_expiry(db_path, column)
    with _CACHE_LOCK:
        if len(_CACHE) >= _CACHE_LIMIT:
            _CACHE.clear()
        _CACHE[key] = value
    return value


def describe(store_root: Union[str, Path], profile: ProfileRecord) -> Optional[dict]:
    """The ``cookieHealth`` section for one profile, or None when nothing is known.

    Only the expiry half is filled: ``probedAt`` stays null so the UI reports
    "not probed" next to the countdown instead of implying a check ran.
    """
    expires_at = earliest_expiry(store_root, profile)
    if expires_at is None:
        return None
    return {
        "expiresAt": expires_at,
        "probedAt": None,
        "probeStatus": None,
        "probeFinalUrl": None,
        "loginPageMarkers": [],
    }
