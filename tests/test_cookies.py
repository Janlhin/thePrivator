"""Cookie import regression tests using synthetic browser-export data only."""

import json
import os
import sqlite3
import stat

import pytest

from theprivator_sidecar import cookies
from theprivator_sidecar.profiles import ProfileStore
from theprivator_sidecar.protocol import PORTABILITY_COOKIE_FILE_INVALID, SidecarError


def browser_cookie(**changes):
    raw = {
        "name": "synthetic-session",
        "value": "synthetic-value",
        "domain": ".example.invalid",
        "path": "/",
        "secure": True,
        "httpOnly": True,
        "hostOnly": False,
        "session": False,
        "sameSite": "Lax",
        "expirationDate": 13_462_401_644.75,
        "storeId": "0",
    }
    raw.update(changes)
    return raw


def import_json(tmp_path, payload):
    source = tmp_path / "cookies.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    return cookies._read_import_payload(source)


@pytest.mark.parametrize("format_name", ["netscape", "cookies-txt", "cookies.txt", "txt"])
def test_legacy_text_export_is_rejected_before_writing(tmp_path, format_name):
    destination = tmp_path / "output.txt"
    destination.write_text("keep existing file")
    with pytest.raises(SidecarError) as error:
        cookies.export_cookies(tmp_path / "store", "unused", destination, format_name)
    assert error.value.code == "PORTABILITY_UNSUPPORTED_FORMAT"
    assert destination.read_text() == "keep existing file"


@pytest.mark.parametrize("same_site", ["Lax", "Strict", "Unspecified", "None"])
@pytest.mark.parametrize("session", [True, False])
def test_public_json_export_uses_browser_array_contract(tmp_path, same_site, session):
    root = tmp_path / "store"
    profile = ProfileStore(root).create("Synthetic")["profile"]
    source = tmp_path / "input.json"
    expected = browser_cookie(
        domain="example.invalid", hostOnly=True, sameSite=same_site,
        session=session, expirationDate=0 if session else 1_900_000_000,
        storeId="Default",
    )
    source.write_text(json.dumps([expected]))
    cookies.replace_cookies(root, profile["id"], source)
    destination = tmp_path / "output.json"
    cookies.export_cookies(root, profile["id"], destination, "json")
    assert json.loads(destination.read_text()) == [expected]
    assert cookies.replace_cookies(root, profile["id"], destination)["importedCount"] == 1


@pytest.mark.parametrize("same_site", ["None", "none", "NONE"])
def test_browser_same_site_none_is_unrestricted(tmp_path, same_site):
    payload = import_json(tmp_path, [browser_cookie(sameSite=same_site)])
    assert payload.cookies[0].same_site == "no_restriction"


def test_browser_json_accepts_utf8_bom(tmp_path):
    source = tmp_path / "cookies.json"
    source.write_text(json.dumps([browser_cookie()]), encoding="utf-8-sig")
    assert len(cookies._read_import_payload(source).cookies) == 1


def test_browser_invalid_entry_reports_index_without_secret(tmp_path):
    with pytest.raises(SidecarError) as error:
        import_json(tmp_path, [browser_cookie(), browser_cookie(sameSite="SECRET-INVALID", value="SECRET-VALUE")])
    assert "Cookie #2" in error.value.message
    assert "SECRET" not in error.value.message


def test_json_syntax_error_reports_position_without_source(tmp_path):
    source = tmp_path / "cookies.json"
    source.write_text('[\n{"value": "SECRET-VALUE",}\n]', encoding="utf-8")
    with pytest.raises(SidecarError) as error:
        cookies._read_import_payload(source)
    assert "line 2" in error.value.message
    assert "SECRET" not in error.value.message


def test_import_browser_array_preserves_unix_epoch_and_flags(tmp_path):
    payload = import_json(tmp_path, [browser_cookie()])
    assert payload.cookies == [
        cookies.CookieDTO(
            domain=".example.invalid",
            host_only=False,
            path="/",
            name="synthetic-session",
            value="synthetic-value",
            secure=True,
            http_only=True,
            expires_unix=13_462_401_644.75,
            same_site="lax",
        )
    ]
    assert (
        cookies.chrome_time_to_unix(
            cookies.unix_time_to_chrome(payload.cookies[0].expires_unix)
        )
        == 13_462_401_644.75
    )
    assert payload.skipped_count == 0


@pytest.mark.parametrize("expiry", [None, 1_900_000_000.25])
def test_browser_session_cookie_has_no_expiry(tmp_path, expiry):
    raw = browser_cookie(session=True)
    if expiry is None:
        del raw["expirationDate"]
    else:
        raw["expirationDate"] = expiry
    assert import_json(tmp_path, [raw]).cookies[0].expires_unix is None


@pytest.mark.parametrize(
    "expiry",
    [
        float("nan"),
        float("inf"),
        -float("inf"),
        True,
        "1900000000",
        -0.5,
        253_402_300_799.5,
    ],
)
def test_browser_invalid_expiry_is_a_safe_validation_error(tmp_path, expiry):
    with pytest.raises(SidecarError) as error:
        import_json(tmp_path, [browser_cookie(expirationDate=expiry)])
    assert error.value.code == PORTABILITY_COOKIE_FILE_INVALID
    assert "synthetic" not in error.value.message


@pytest.mark.parametrize(
    "same_site, expected",
    [
        ("Lax", "lax"),
        ("STRICT", "strict"),
        ("Strict", "strict"),
        ("Unspecified", "unspecified"),
        ("unspecified", "unspecified"),
        ("no_restriction", "no_restriction"),
    ],
)
def test_browser_same_site_variants(tmp_path, same_site, expected):
    assert (
        import_json(tmp_path, [browser_cookie(sameSite=same_site)]).cookies[0].same_site
        == expected
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"session": "true"},
        {"session": False, "expirationDate": None},
        {"secure": 1},
        {"httpOnly": "false"},
        {"hostOnly": None},
        {"sameSite": "invalid"},
        {"path": "relative"},
        {"name": "bad\nname"},
    ],
)
def test_browser_invalid_fields_reject_entire_import(tmp_path, changes):
    with pytest.raises(SidecarError) as error:
        import_json(tmp_path, [browser_cookie(), browser_cookie(**changes)])
    assert error.value.code == PORTABILITY_COOKIE_FILE_INVALID


@pytest.mark.parametrize("row", [None, "cookie", 12, []])
def test_browser_non_object_rows_rejected(tmp_path, row):
    with pytest.raises(SidecarError):
        import_json(tmp_path, [row])


@pytest.mark.parametrize("host_only", [True, False])
def test_browser_scope_normalized_before_dedup_and_db_export(tmp_path, host_only):
    root = tmp_path / "store"
    profile = ProfileStore(root).create("Synthetic")["profile"]
    source = tmp_path / "cookies.json"
    value = "  synthetic=值;+/%  "
    source.write_text(json.dumps([
        browser_cookie(domain=".example.invalid", hostOnly=host_only),
        browser_cookie(domain="example.invalid", hostOnly=host_only, value=value),
    ]))
    expected_domain = "example.invalid" if host_only else ".example.invalid"
    parsed = cookies._read_import_payload(source)
    assert [cookie.domain for cookie in parsed.cookies] == [expected_domain] * 2
    result = cookies.replace_cookies(root, profile["id"], source)
    assert result["importedCount"] == 1
    assert result["skippedCount"] == 1
    assert result["warnings"][0]["code"] == "IMPORT_DUPLICATE_REPLACED"
    database = root / profile["storage"]["userDataDir"] / "Default" / "Network" / "Cookies"
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT host_key, value FROM cookies").fetchall() == [
            (expected_domain, value)
        ]
    destination = tmp_path / "export.json"
    exported = cookies.export_cookies(root, profile["id"], destination, "json")
    assert exported["exportedCount"] == 1
    round_trip = cookies._read_import_payload(destination).cookies[0]
    assert round_trip.domain == expected_domain
    assert round_trip.host_only is host_only
    assert round_trip.value == value
    assert cookies.replace_cookies(root, profile["id"], destination)["importedCount"] == 1
    cookies.export_cookies(root, profile["id"], destination, "json")
    assert cookies._read_import_payload(destination).cookies == [round_trip]


@pytest.mark.parametrize("metadata", [
    {"partitionKey": {"topLevelSite": "https://synthetic.invalid", "hasCrossSiteAncestor": True}},
    {"partitionKey": "https://synthetic.invalid"},
    {"partitionKey": {}},
    {"partitionKey": ""},
    {"partitionKey": False},
    {"partitioned": True},
    {"partitioned": "false"},
    {"partitioned": 0},
    {"partitioned": None},
    {"partitionKeyOpaque": True},
    {"partitionKeyOpaque": "false"},
    {"partitionKey": {"topLevelSite": "https://synthetic.invalid"}, "partitioned": False},
])
def test_browser_partition_metadata_rejected_without_mutating_db(tmp_path, metadata):
    root = tmp_path / "store"
    profile = ProfileStore(root).create("Synthetic")["profile"]
    source = tmp_path / "cookies.json"
    source.write_text(json.dumps([browser_cookie(name="synthetic-existing")]))
    cookies.replace_cookies(root, profile["id"], source)
    database = root / profile["storage"]["userDataDir"] / "Default" / "Network" / "Cookies"
    with sqlite3.connect(database) as connection:
        before = connection.execute("SELECT * FROM cookies").fetchall()
    source.write_text(json.dumps([
        browser_cookie(name="synthetic-new"),
        browser_cookie(value="synthetic-secret", **metadata),
    ]))
    with pytest.raises(SidecarError) as error:
        cookies.replace_cookies(root, profile["id"], source)
    assert error.value.code == PORTABILITY_COOKIE_FILE_INVALID
    assert error.value.message == "Cookie import file is invalid. Cookie #2 failed validation."
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT * FROM cookies").fetchall() == before
    destination = tmp_path / "export.json"
    cookies.export_cookies(root, profile["id"], destination, "json")
    assert [cookie.name for cookie in cookies._read_import_payload(destination).cookies] == [
        "synthetic-existing"
    ]


@pytest.mark.parametrize("metadata", [
    {}, {"partitioned": False}, {"partitionKey": None},
    {"partitionKeyOpaque": False},
    {"partitioned": False, "partitionKey": None, "partitionKeyOpaque": False},
])
def test_browser_explicit_unpartitioned_metadata_accepted(tmp_path, metadata):
    assert import_json(tmp_path, [browser_cookie(**metadata)]).cookies[0].value == "synthetic-value"


def test_empty_browser_array(tmp_path):
    assert import_json(tmp_path, []).cookies == []


def test_existing_formats_and_package_contract_unchanged(tmp_path):
    dto = cookies.CookieDTO(
        "example.invalid", True, "/", "synthetic", "value", False, False, 1_900_000_000
    )
    text, _ = cookies._serialize_cookies([dto], cookies.FORMAT_THEPRIVATOR_JSON)
    assert import_json(tmp_path, json.loads(text)).cookies == [dto]
    assert cookies.parse_theprivator_cookie_payload_bytes(text.encode()).cookies == [
        dto
    ]
    with pytest.raises(SidecarError):
        cookies.parse_theprivator_cookie_payload_bytes(
            json.dumps([browser_cookie()]).encode()
        )
    raw = json.loads(text)
    raw["cookies"][0]["storeId"] = "0"
    with pytest.raises(SidecarError):
        import_json(tmp_path, raw)
    source = tmp_path / "cookies.txt"
    source.write_text(
        "example.invalid\tFALSE\t/\tFALSE\t1900000000\tsynthetic\tvalue\n"
    )
    parsed = cookies._read_import_payload(source).cookies[0]
    assert parsed.expires_unix == dto.expires_unix
    assert parsed.host_only is True


@pytest.mark.parametrize("expiry", [0, 253_402_300_799, 13_462_401_644.75])
def test_browser_expiry_round_trip_through_sqlite(tmp_path, expiry):
    root = tmp_path / "store"
    profile = ProfileStore(root).create("Synthetic")["profile"]
    source = tmp_path / "cookies.json"
    source.write_text(json.dumps([browser_cookie(expirationDate=expiry)]))
    result = cookies.replace_cookies(root, profile["id"], source)
    assert result["importedCount"] == 1
    database = (
        root / profile["storage"]["userDataDir"] / "Default" / "Network" / "Cookies"
    )
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT expires_utc, is_secure, is_httponly, samesite FROM cookies"
        ).fetchone()
    assert row == (cookies.unix_time_to_chrome(expiry), 1, 1, 1)


@pytest.mark.parametrize("expiry", [1_900_000_000.093325, 13_462_401_644.093325])
def test_browser_json_preserves_fractional_expiry_through_database(tmp_path, expiry):
    root = tmp_path / "store"
    profile = ProfileStore(root).create("Synthetic")["profile"]
    source = tmp_path / "input.json"
    source.write_text(json.dumps([browser_cookie(expirationDate=expiry)]))
    cookies.replace_cookies(root, profile["id"], source)
    destination = tmp_path / "output.json"
    cookies.export_cookies(root, profile["id"], destination, "json")
    exported = json.loads(destination.read_text())
    assert exported[0]["expirationDate"] == expiry
    assert cookies._read_import_payload(destination).cookies[0].expires_unix == expiry


def test_read_only_connection_escapes_hash_and_percent_in_path(tmp_path):
    database = tmp_path / "weird#dir" / "pct%20dir" / "Cookies"
    database.parent.mkdir(parents=True)
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE cookies (host_key TEXT, name TEXT, path TEXT)")
        connection.execute("INSERT INTO cookies VALUES ('example.invalid', 'synthetic', '/')")
    connection = cookies._connect_cookie_db(database, read_only=True)
    try:
        assert [tuple(row) for row in connection.execute("SELECT name FROM cookies")] == [
            ("synthetic",)
        ]
        with pytest.raises(sqlite3.OperationalError):
            connection.execute("CREATE TABLE should_not_exist (x INT)")
    finally:
        connection.close()


@pytest.mark.skipif(os.name != "posix", reason="POSIX mode bits are not meaningful on this platform")
def test_cookie_export_is_atomic_and_private(tmp_path, monkeypatch):
    root = tmp_path / "store"
    profile = ProfileStore(root).create("Synthetic")["profile"]
    source = tmp_path / "input.json"
    source.write_text(json.dumps([browser_cookie(value="synthetic-secret")]), encoding="utf-8")
    cookies.replace_cookies(root, profile["id"], source)

    destination = tmp_path / "output.json"
    destination.write_text("previous export", encoding="utf-8")
    os.chmod(destination, 0o644)
    cookies.export_cookies(root, profile["id"], destination, "json")
    assert stat.S_IMODE(destination.stat().st_mode) == 0o600
    assert json.loads(destination.read_text(encoding="utf-8"))[0]["value"] == "synthetic-secret"
    assert not list(tmp_path.glob(".*.tmp"))

    def fail_replace(source_path, destination_path):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(cookies.os, "replace", fail_replace)
    source.write_text(json.dumps([browser_cookie(value="different-secret")]), encoding="utf-8")
    with pytest.raises(SidecarError) as error:
        cookies.export_cookies(root, profile["id"], destination, "json")
    assert error.value.code == "PORTABILITY_COOKIE_WRITE_FAILED"
    assert destination.read_text(encoding="utf-8").find("different-secret") == -1
    assert not list(tmp_path.glob(".*.tmp"))


def test_partitioned_cookie_rows_are_skipped_instead_of_widened(tmp_path):
    root = tmp_path / "store"
    profile = ProfileStore(root).create("Synthetic")["profile"]
    database = root / profile["storage"]["userDataDir"] / "Default" / "Network" / "Cookies"
    database.parent.mkdir(parents=True)
    now = cookies.unix_time_to_chrome(1_900_000_000)
    with sqlite3.connect(database) as connection:
        connection.execute(cookies._CANONICAL_COOKIE_SCHEMA)
        connection.executemany(
            "INSERT INTO cookies (creation_utc, host_key, top_frame_site_key, name, value, "
            "path, expires_utc, is_secure, is_httponly, last_access_utc) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, ?)",
            [
                (now, "example.invalid", "", "synthetic", "global-value", "/", now, now),
                (now, "example.invalid", "https://other.invalid", "synthetic", "partitioned-value", "/", now, now),
            ],
        )
    destination = tmp_path / "output.json"
    result = cookies.export_cookies(root, profile["id"], destination, "json")
    assert result["exportedCount"] == 1
    assert result["skippedCount"] == 1
    assert {warning["code"]: warning["count"] for warning in result["warnings"]} == {
        "COOKIE_ROW_UNSUPPORTED": 1
    }
    assert [cookie["value"] for cookie in json.loads(destination.read_text(encoding="utf-8"))] == [
        "global-value"
    ]


@pytest.mark.parametrize(
    "include_subdomains, expected_domain, expected_host_only",
    [
        ("FALSE", "example.invalid", True),
        ("TRUE", ".example.invalid", False),
    ],
)
def test_netscape_leading_dot_honors_host_only(
    tmp_path, include_subdomains, expected_domain, expected_host_only
):
    source = tmp_path / "cookies.txt"
    source.write_text(
        f".example.invalid\t{include_subdomains}\t/\tFALSE\t1900000000\tsynthetic\tvalue\n",
        encoding="utf-8",
    )
    parsed = cookies._read_import_payload(source).cookies[0]
    assert parsed.domain == expected_domain
    assert parsed.host_only is expected_host_only

    root = tmp_path / "store"
    profile = ProfileStore(root).create("Synthetic")["profile"]
    cookies.replace_cookies(root, profile["id"], source)
    database = root / profile["storage"]["userDataDir"] / "Default" / "Network" / "Cookies"
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT host_key FROM cookies").fetchall() == [(expected_domain,)]


def _seed_export_profile(tmp_path):
    root = tmp_path / "store"
    profile = ProfileStore(root).create("Synthetic")["profile"]
    source = tmp_path / "input.json"
    source.write_text(json.dumps([browser_cookie()]))
    cookies.replace_cookies(root, profile["id"], source)
    return profile


@pytest.mark.skipif(os.name != "posix", reason="chmod mode bits require POSIX")
def test_export_file_is_written_owner_only(tmp_path):
    profile = _seed_export_profile(tmp_path)
    destination = tmp_path / "output.json"

    cookies.export_cookies(tmp_path / "store", profile["id"], destination, "json")

    assert stat.S_IMODE(destination.stat().st_mode) == 0o600


def test_export_restricts_temporary_and_final_paths_on_every_platform(tmp_path, monkeypatch):
    profile = _seed_export_profile(tmp_path)
    destination = tmp_path / "output.json"
    restricted = []
    monkeypatch.setattr(
        cookies, "restrict_owner_only", lambda path, mode: restricted.append((path, mode))
    )

    cookies.export_cookies(tmp_path / "store", profile["id"], destination, "json")

    # The temporary that became the final file is restricted under both names,
    # which is what keeps the export owner-only between write and rename on
    # Windows, where os.chmod never touches inherited ACEs.
    assert {mode for _, mode in restricted} == {0o600}
    assert destination in {path for path, _ in restricted}
    assert any(path != destination and path.name.startswith(".output.json") for path, _ in restricted)
