"""Cookie expiry for the health column, read from synthetic cookie stores."""

import json
import sqlite3
from datetime import datetime, timezone
from types import SimpleNamespace

from theprivator_sidecar import cookie_health, cookies, engines
from theprivator_sidecar.cookies import replace_cookies
from theprivator_sidecar.profiles import ProfileStore


def iso(unix_seconds):
    return datetime.fromtimestamp(unix_seconds, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def browser_cookie(name, expiration_date, session=False):
    return {
        "name": name,
        "value": "synthetic-value",
        "domain": "example.invalid",
        "path": "/",
        "secure": True,
        "httpOnly": True,
        "hostOnly": True,
        "session": session,
        "sameSite": "Lax",
        "expirationDate": expiration_date,
        "storeId": "0",
    }


def test_chromium_listing_carries_the_soonest_expiry(tmp_path):
    root = tmp_path / "store"
    profile = ProfileStore(root).create("Synthetic")["profile"]
    source = tmp_path / "cookies.json"
    source.write_text(
        json.dumps(
            [
                browser_cookie("later", 1_900_000_000),
                browser_cookie("sooner", 1_800_000_000),
                browser_cookie("session", 0, session=True),
            ]
        ),
        encoding="utf-8",
    )
    replace_cookies(root, profile["id"], source)

    listing = ProfileStore(root).list()
    health = listing["profiles"][0]["cookieHealth"]

    # The session cookie has no expiry and must not win the MIN.
    assert health["expiresAt"] == iso(1_800_000_000)
    # Nothing probed, so the column keeps saying so instead of implying a check.
    assert health["probedAt"] is None
    assert health["probeStatus"] is None
    assert health["loginPageMarkers"] == []


def test_profile_without_a_database_reports_nothing(tmp_path):
    root = tmp_path / "store"
    ProfileStore(root).create("Fresh")
    listing = ProfileStore(root).list()
    assert "cookieHealth" not in listing["profiles"][0]


def test_soonest_expiry_skips_rows_without_a_horizon(tmp_path):
    database = tmp_path / "Cookies"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE cookies (expires_utc INTEGER NOT NULL)")
    connection.executemany(
        "INSERT INTO cookies VALUES (?)",
        [(0,), (13_300_000_000_000_000,), (13_500_000_000_000_000,)],
    )
    connection.commit()
    connection.close()

    stamp = cookies.chrome_time_to_unix(13_300_000_000_000_000)
    expected = cookie_health._iso_from_unix(stamp)
    assert cookie_health._soonest_expiry(database, "expires_utc") == expected


def test_firefox_database_uses_its_own_expiry_column(tmp_path):
    root = tmp_path / "store"
    profile_dir = root / "profiles" / "fox"
    profile_dir.mkdir(parents=True)
    database = profile_dir / "cookies.sqlite"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE cookies (host TEXT, name TEXT, expiry INTEGER)")
    connection.executemany(
        "INSERT INTO cookies VALUES ('example.invalid', ?, ?)",
        [("session", 0), ("sooner", 1_800_000_000), ("later", 1_900_000_000)],
    )
    connection.commit()
    connection.close()

    profile = SimpleNamespace(
        engine=engines.ENGINE_FIREFOX,
        storage=SimpleNamespace(profileDir="profiles/fox"),
    )
    assert cookie_health.earliest_expiry(root, profile) == iso(1_800_000_000)


def test_profile_directory_cannot_escape_the_store(tmp_path):
    root = tmp_path / "store"
    profile = SimpleNamespace(
        engine=engines.ENGINE_FIREFOX,
        storage=SimpleNamespace(profileDir="../escape"),
    )
    assert cookie_health._firefox_profile_dir(root, profile) is None


def test_soonest_expiry_handles_hash_and_percent_in_the_database_path(tmp_path):
    database = tmp_path / "weird#dir" / "pct%20dir" / "Cookies"
    database.parent.mkdir(parents=True)
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE cookies (expires_utc INTEGER NOT NULL)")
    connection.executemany("INSERT INTO cookies VALUES (?)", [(0,), (13_300_000_000_000_000,)])
    connection.commit()
    connection.close()

    stamp = cookies.chrome_time_to_unix(13_300_000_000_000_000)
    assert cookie_health._soonest_expiry(database, "expires_utc") == iso(stamp)

