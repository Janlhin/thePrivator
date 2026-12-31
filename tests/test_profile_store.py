"""Tests for the sidecar-owned persistent profile store."""

import copy
import json
import os
import stat
from pathlib import Path
from typing import Any, Mapping

import pytest

from theprivator_sidecar.identity import DEFAULT_REAL_IDENTITY, IDENTITY_VERSION, curated_preset
from theprivator_sidecar.proxy import (
    CREDENTIAL_STATE_CONFIGURED,
    CREDENTIAL_STATE_NONE,
    DIRECT_PROXY_MODE,
    FIXED_SERVER_PROXY_MODE,
    PROXY_VERSION,
    default_proxy_config,
)
from theprivator_sidecar.profiles import (
    PROFILE_DELETE_FAILED,
    PROFILE_DUPLICATE_NAME,
    PROFILE_INVALID_NAME,
    PROFILE_NOT_FOUND,
    PROFILE_STORE_CORRUPT,
    PROFILE_STORE_WRITE_FAILED,
    ProfileRecord,
    ProfileStore,
    STORE_VERSION,
)
from theprivator_sidecar.protocol import (
    IDENTITY_INVALID,
    IDENTITY_UNSUPPORTED_MODE,
    INVALID_REQUEST,
    PROXY_INVALID,
    PROXY_PAC_UNSUPPORTED,
    SidecarError,
)


def assert_profile_error(exc_info, code):
    error = exc_info.value
    assert isinstance(error, SidecarError)
    assert error.code == code
    assert error.recoverable is True
    assert error.detail_ref.startswith("sidecar-")
    return error


def profile_names(result):
    return [profile["name"] for profile in result["profiles"]]


def assert_default_identity(profile: Mapping[str, Any]) -> None:
    assert profile["identity"] == DEFAULT_REAL_IDENTITY
    assert profile["identity"]["identityVersion"] == IDENTITY_VERSION


def assert_public_direct_proxy(profile: Mapping[str, Any]) -> None:
    assert profile["proxy"] == {
        "proxyVersion": PROXY_VERSION,
        "mode": DIRECT_PROXY_MODE,
        "credentialState": CREDENTIAL_STATE_NONE,
        "summary": "Direct connection",
    }
    assert profile["defaults"]["proxyMode"] == DIRECT_PROXY_MODE


def assert_store_direct_proxy(profile: Mapping[str, Any]) -> None:
    assert profile["proxy"] == default_proxy_config()
    assert profile["defaults"]["proxyMode"] == DIRECT_PROXY_MODE


def assert_public_profile_has_no_proxy_credentials(profile: Mapping[str, Any]) -> None:
    encoded = json.dumps(profile, ensure_ascii=False, sort_keys=True)
    assert "credentials" not in profile["proxy"]
    assert "username" not in encoded
    assert "password" not in encoded
    assert "proxy-user-sentinel" not in encoded
    assert "proxy-pass-sentinel" not in encoded


def assert_no_runtime_or_absolute_truth(profile: Mapping[str, Any], root: Path) -> None:
    forbidden_keys = {
        "pid",
        "status",
        "process",
        "command",
        "debugPort",
        "remoteDebuggingPort",
        "remoteControlPort",
        "startedAt",
        "stoppedAt",
    }
    encoded = json.dumps(profile, ensure_ascii=False, sort_keys=True)
    assert forbidden_keys.isdisjoint(profile.keys())
    assert not any(f'"{key}"' in encoded for key in forbidden_keys)
    assert str(root) not in encoded
    assert not Path(profile["storage"]["profileDir"]).is_absolute()
    assert not Path(profile["storage"]["userDataDir"]).is_absolute()


def with_identity_change(identity: Mapping[str, Any], path: list[str], value: Any) -> dict[str, Any]:
    changed = copy.deepcopy(identity)
    target: dict[str, Any] = changed
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return changed


def write_profiles_payload(root: Path, payload: Mapping[str, Any]) -> Path:
    store_file = root / "profile-store" / "profiles.json"
    store_file.parent.mkdir(parents=True)
    store_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return store_file


# Sections that did not exist before store v4. An older payload must not carry
# them, or from_dict rightly rejects it as a shape that version never wrote.
_POST_V3_SECTIONS = ("organization", "launch", "lifecycle", "sync")


def _without_post_v3_sections(payload: dict[str, Any]) -> dict[str, Any]:
    for section in _POST_V3_SECTIONS:
        payload.pop(section, None)
    return payload


def v1_profile_payload(name: str = "Legacy") -> dict[str, Any]:
    payload = _without_post_v3_sections(ProfileRecord.create(name).to_store_dict())
    payload.pop("identity", None)
    payload.pop("proxy", None)
    return payload


def v2_profile_payload(name: str = "Legacy", identity: Mapping[str, Any] | None = None) -> dict[str, Any]:
    payload = _without_post_v3_sections(ProfileRecord.create(name).to_store_dict())
    payload.pop("proxy", None)
    if identity is not None:
        payload["identity"] = copy.deepcopy(identity)
    return payload


def public_equivalent_for_store_profile(store_profile: Mapping[str, Any], public_proxy: Mapping[str, Any]) -> dict[str, Any]:
    public = copy.deepcopy(dict(store_profile))
    public["proxy"] = dict(public_proxy)
    return public


def test_empty_store_returns_versioned_empty_collection(tmp_path):
    # Version 5 adds a durable proxy revision without discarding v4 metadata.
    assert STORE_VERSION == 5
    result = ProfileStore(tmp_path).list()

    assert result == {"storeVersion": STORE_VERSION, "profiles": [], "count": 0}


def test_create_profile_persists_defaults_and_relative_storage_paths(tmp_path):
    store = ProfileStore(tmp_path)

    result = store.create("Research")

    assert result["storeVersion"] == STORE_VERSION
    assert result["count"] == 1
    assert len(result["profiles"]) == 1
    assert result["profile"] == result["profiles"][0]

    profile = result["profile"]
    assert profile["id"]
    assert profile["name"] == "Research"
    assert profile["createdAt"].endswith("Z")
    assert profile["updatedAt"].endswith("Z")
    assert profile["defaults"] == {
        "browser": "chromium",
        "startUrl": "about:blank",
        "proxyMode": "direct",
        "fingerprintMode": "disabled",
    }
    assert profile["storage"] == {
        "profileDir": f"profile-store/profiles/{profile['id']}",
        "userDataDir": f"profile-store/profiles/{profile['id']}/user-data",
    }
    assert_default_identity(profile)
    assert_public_direct_proxy(profile)
    assert_public_profile_has_no_proxy_credentials(profile)
    assert_no_runtime_or_absolute_truth(profile, tmp_path)
    assert not Path(profile["storage"]["profileDir"]).is_absolute()
    assert not Path(profile["storage"]["userDataDir"]).is_absolute()
    assert Path(tmp_path, profile["storage"]["userDataDir"]).is_dir()

    store_payload = json.loads(Path(tmp_path, "profile-store", "profiles.json").read_text())
    assert store_payload["storeVersion"] == STORE_VERSION
    stored_profile = store_payload["profiles"][0]
    assert_store_direct_proxy(stored_profile)
    assert public_equivalent_for_store_profile(stored_profile, profile["proxy"]) == profile
    assert "metadata" not in profile
    assert_no_runtime_or_absolute_truth(profile, tmp_path)

    reloaded = ProfileStore(tmp_path).list()
    assert reloaded["profiles"] == [profile]
    assert reloaded["count"] == 1


def test_v1_profiles_migrate_to_v3_with_default_identity_direct_proxy_and_rewrite(tmp_path):
    legacy_profile = v1_profile_payload("Legacy Research")
    store_file = write_profiles_payload(
        tmp_path,
        {"storeVersion": 1, "profiles": [legacy_profile]},
    )

    result = ProfileStore(tmp_path).list()

    profile = result["profiles"][0]
    assert result["storeVersion"] == STORE_VERSION
    assert profile["id"] == legacy_profile["id"]
    assert profile["name"] == "Legacy Research"
    assert profile["storage"] == legacy_profile["storage"]
    assert_default_identity(profile)
    assert_public_direct_proxy(profile)
    persisted = json.loads(store_file.read_text(encoding="utf-8"))
    stored_profile = persisted["profiles"][0]
    assert persisted["storeVersion"] == STORE_VERSION
    assert_store_direct_proxy(stored_profile)
    assert public_equivalent_for_store_profile(stored_profile, profile["proxy"]) == profile
    assert ProfileStore(tmp_path).list()["profiles"] == [profile]


def test_v2_profiles_migrate_to_v3_preserving_identity_storage_and_direct_proxy(tmp_path):
    identity = curated_preset("ubuntu-linux-chrome-120")
    legacy_profile = v2_profile_payload("Legacy Research", identity=identity)
    store_file = write_profiles_payload(
        tmp_path,
        {"storeVersion": 2, "profiles": [legacy_profile]},
    )

    result = ProfileStore(tmp_path).list()

    profile = result["profiles"][0]
    assert result["storeVersion"] == STORE_VERSION
    assert profile["id"] == legacy_profile["id"]
    assert profile["storage"] == legacy_profile["storage"]
    assert profile["identity"] == identity
    assert_public_direct_proxy(profile)
    persisted = json.loads(store_file.read_text(encoding="utf-8"))
    stored_profile = persisted["profiles"][0]
    assert persisted["storeVersion"] == STORE_VERSION
    assert stored_profile["identity"] == identity
    assert_store_direct_proxy(stored_profile)
    assert public_equivalent_for_store_profile(stored_profile, profile["proxy"]) == profile


def test_migration_write_failure_still_serves_the_v1_library_read_only(tmp_path, monkeypatch):
    """A store that cannot be rewritten must still be readable.

    Migration used to raise the write error out of what the caller issued as a
    read, so on a read-only or full volume the entire profile library became
    inaccessible -- taking get(), and therefore launching, with it. Every record
    parsed fine; only persisting the newer form failed.
    """
    legacy_payload = {"storeVersion": 1, "profiles": [v1_profile_payload("Legacy Research")]}
    store_file = write_profiles_payload(tmp_path, legacy_payload)
    original = store_file.read_text(encoding="utf-8")

    def fail_replace(source, destination):
        raise OSError("simulated migration replace failure")

    monkeypatch.setattr("theprivator_sidecar.profiles.os.replace", fail_replace)

    result = ProfileStore(tmp_path).list()

    assert result["storeVersion"] == STORE_VERSION
    assert profile_names(result) == ["Legacy Research"]
    assert store_file.read_text(encoding="utf-8") == original

def test_migration_write_failure_still_serves_the_v2_library_read_only(tmp_path, monkeypatch):
    """A store that cannot be rewritten must still be readable.

    Migration used to raise the write error out of what the caller issued as a
    read, so on a read-only or full volume the entire profile library became
    inaccessible -- taking get(), and therefore launching, with it. Every record
    parsed fine; only persisting the newer form failed.
    """
    legacy_payload = {"storeVersion": 2, "profiles": [v2_profile_payload("Legacy Research")]}
    store_file = write_profiles_payload(tmp_path, legacy_payload)
    original = store_file.read_text(encoding="utf-8")

    def fail_replace(source, destination):
        raise OSError("simulated migration replace failure")

    monkeypatch.setattr("theprivator_sidecar.profiles.os.replace", fail_replace)

    result = ProfileStore(tmp_path).list()

    assert result["storeVersion"] == STORE_VERSION
    assert profile_names(result) == ["Legacy Research"]
    assert store_file.read_text(encoding="utf-8") == original

def test_v1_records_missing_m001_fields_remain_corrupt_without_rewrite(tmp_path):
    payload = {"storeVersion": 1, "profiles": [{"id": v1_profile_payload()["id"], "name": "Missing"}]}
    store_file = write_profiles_payload(tmp_path, payload)
    original = store_file.read_text(encoding="utf-8")

    with pytest.raises(SidecarError) as exc_info:
        ProfileStore(tmp_path).list()

    assert_profile_error(exc_info, PROFILE_STORE_CORRUPT)
    assert store_file.read_text(encoding="utf-8") == original


def test_v2_record_missing_identity_raises_identity_error_without_rewrite(tmp_path):
    profile = v2_profile_payload("Broken")
    profile.pop("identity", None)
    payload = {"storeVersion": 2, "profiles": [profile]}
    store_file = write_profiles_payload(tmp_path, payload)
    original = store_file.read_text(encoding="utf-8")

    with pytest.raises(SidecarError) as exc_info:
        ProfileStore(tmp_path).list()

    assert_profile_error(exc_info, IDENTITY_INVALID)
    assert store_file.read_text(encoding="utf-8") == original


@pytest.mark.parametrize(
    ("mutate", "expected_code"),
    [
        (lambda profile: profile.pop("proxy", None), PROXY_INVALID),
        (
            lambda profile: profile.__setitem__(
                "proxy", {"proxyVersion": PROXY_VERSION, "mode": DIRECT_PROXY_MODE, "unexpected": True}
            ),
            PROXY_INVALID,
        ),
        (
            lambda profile: profile.__setitem__(
                "proxy", {"proxyVersion": PROXY_VERSION, "mode": "system"}
            ),
            PROXY_PAC_UNSUPPORTED,
        ),
        (
            lambda profile: profile.__setitem__(
                "proxy",
                {
                    "proxyVersion": PROXY_VERSION,
                    "mode": FIXED_SERVER_PROXY_MODE,
                    "protocol": "http",
                    "host": "proxy.example.invalid",
                    "port": 8080,
                    "credentials": {"username": "proxy-user-sentinel", "password": ""},
                },
            ),
            PROXY_INVALID,
        ),
    ],
)
def test_malformed_v3_proxy_store_fails_without_rewrite(tmp_path, mutate, expected_code):
    profile = ProfileRecord.create("Broken").to_store_dict()
    mutate(profile)
    payload = {"storeVersion": STORE_VERSION, "profiles": [profile]}
    store_file = write_profiles_payload(tmp_path, payload)
    original = store_file.read_text(encoding="utf-8")

    with pytest.raises(SidecarError) as exc_info:
        ProfileStore(tmp_path).list()

    assert_profile_error(exc_info, expected_code)
    assert store_file.read_text(encoding="utf-8") == original


def test_v3_record_missing_identity_raises_identity_error_without_rewrite(tmp_path):
    profile = ProfileRecord.create("Broken").to_store_dict()
    profile.pop("identity", None)
    payload = {"storeVersion": STORE_VERSION, "profiles": [profile]}
    store_file = write_profiles_payload(tmp_path, payload)
    original = store_file.read_text(encoding="utf-8")

    with pytest.raises(SidecarError) as exc_info:
        ProfileStore(tmp_path).list()

    assert_profile_error(exc_info, IDENTITY_INVALID)
    assert store_file.read_text(encoding="utf-8") == original


def test_unsupported_store_version_remains_corrupt_without_rewrite(tmp_path):
    payload = {"storeVersion": 2.5, "profiles": []}
    store_file = write_profiles_payload(tmp_path, payload)
    original = store_file.read_text(encoding="utf-8")

    with pytest.raises(SidecarError) as exc_info:
        ProfileStore(tmp_path).list()

    assert_profile_error(exc_info, PROFILE_STORE_CORRUPT)
    assert store_file.read_text(encoding="utf-8") == original


def test_optional_profile_metadata_round_trips_without_changing_storage_invariants(tmp_path):
    metadata = {
        "source": "legacy-theprivator",
        "format": "legacy-profile",
        "legacyFolder": "profile-one",
        "legacyName": "Research",
        "chromiumVersion": "116.0.0",
        "hasUserData": True,
    }
    profile = ProfileRecord.create("Imported", metadata=metadata)
    store_file = Path(tmp_path, "profile-store", "profiles.json")
    store_file.parent.mkdir(parents=True)
    store_file.write_text(
        json.dumps(
            {"storeVersion": STORE_VERSION, "profiles": [profile.to_store_dict()]},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    result = ProfileStore(tmp_path).list()

    stored_profile = result["profiles"][0]
    assert stored_profile["metadata"] == metadata
    assert_default_identity(stored_profile)
    assert stored_profile["storage"] == {
        "profileDir": f"profile-store/profiles/{stored_profile['id']}",
        "userDataDir": f"profile-store/profiles/{stored_profile['id']}/user-data",
    }
    assert not Path(stored_profile["storage"]["profileDir"]).is_absolute()
    assert not Path(stored_profile["storage"]["userDataDir"]).is_absolute()


def test_create_imported_profile_uses_canonical_validation_storage_and_metadata(tmp_path):
    store = ProfileStore(tmp_path)
    metadata = {
        "source": "legacy-theprivator",
        "format": "legacy-profile",
        "legacyFolder": "profile-one",
        "hasUserData": False,
    }

    result = store.create_imported("Imported", metadata=metadata)

    profile = result["profile"]
    assert profile["name"] == "Imported"
    assert profile["metadata"] == metadata
    assert_default_identity(profile)
    assert profile["storage"] == {
        "profileDir": f"profile-store/profiles/{profile['id']}",
        "userDataDir": f"profile-store/profiles/{profile['id']}/user-data",
    }
    assert Path(tmp_path, profile["storage"]["userDataDir"]).is_dir()
    assert ProfileStore(tmp_path).list()["profiles"] == [profile]


@pytest.mark.parametrize("name", ["Bad/Name", "Trailing "])
def test_create_imported_profile_reuses_name_validation(tmp_path, name):
    with pytest.raises(SidecarError) as exc_info:
        ProfileStore(tmp_path).create_imported(name, metadata={"source": "legacy-theprivator"})

    assert_profile_error(exc_info, PROFILE_INVALID_NAME)


def test_create_imported_profile_reuses_duplicate_name_validation(tmp_path):
    store = ProfileStore(tmp_path)
    store.create("Research")

    with pytest.raises(SidecarError) as exc_info:
        store.create_imported("research", metadata={"source": "legacy-theprivator"})

    assert_profile_error(exc_info, PROFILE_DUPLICATE_NAME)


def test_profile_metadata_must_be_json_safe_object(tmp_path):
    profile = ProfileRecord.create("Imported")
    payload = profile.to_store_dict()
    payload["metadata"] = ["not", "an", "object"]
    store_file = Path(tmp_path, "profile-store", "profiles.json")
    store_file.parent.mkdir(parents=True)
    store_file.write_text(
        json.dumps({"storeVersion": STORE_VERSION, "profiles": [payload]}),
        encoding="utf-8",
    )

    with pytest.raises(SidecarError) as exc_info:
        ProfileStore(tmp_path).list()

    assert_profile_error(exc_info, PROFILE_STORE_CORRUPT)


def test_profile_metadata_rejects_paths_proxy_like_values_and_debug_ports(tmp_path):
    unsafe_metadata_values = [
        {"source": "legacy-theprivator", "absolutePath": str(tmp_path / "secret")},
        {"source": "legacy-theprivator", "proxyUrl": "http://proxy.example.invalid"},
        {"source": "legacy-theprivator", "credentials": {"username": "proxy-user-sentinel"}},
        {"source": "legacy-theprivator", "remoteControlPort": 9222},
    ]

    for metadata in unsafe_metadata_values:
        with pytest.raises(SidecarError) as exc_info:
            ProfileRecord.create("Imported", metadata=metadata)
        assert_profile_error(exc_info, PROFILE_STORE_CORRUPT)


def test_list_sorts_profiles_case_insensitively_and_mutations_return_refreshed_arrays(tmp_path):
    store = ProfileStore(tmp_path)

    beta = store.create("beta")
    assert profile_names(beta) == ["beta"]
    alpha = store.create("Alpha")
    assert profile_names(alpha) == ["Alpha", "beta"]
    gamma = store.create("gamma")
    assert profile_names(gamma) == ["Alpha", "beta", "gamma"]

    beta_id = next(profile["id"] for profile in gamma["profiles"] if profile["name"] == "beta")
    identity = curated_preset("ubuntu-linux-chrome-120")
    identity_result = store.apply_identity_preset(beta_id, "ubuntu-linux-chrome-120")
    assert identity_result["warnings"] == []
    assert identity_result["profile"]["identity"] == identity

    renamed = store.update(beta_id, "Delta")

    assert renamed["profile"]["name"] == "Delta"
    assert renamed["profile"]["identity"] == identity
    assert profile_names(renamed) == ["Alpha", "Delta", "gamma"]
    assert renamed["count"] == 3


def test_update_identity_persists_suspicious_identity_and_returns_warnings(tmp_path):
    store = ProfileStore(tmp_path)
    profile = store.create("Research")["profile"]
    suspicious_identity = with_identity_change(
        with_identity_change(curated_preset("windows-10-chrome-120"), ["screen", "width"], 900),
        ["screen", "height"],
        1440,
    )

    result = store.update_identity(profile["id"], suspicious_identity)

    assert result["profile"]["identity"] == suspicious_identity
    warning_codes = {warning["code"] for warning in result["warnings"]}
    assert "IDENTITY_DESKTOP_PORTRAIT_SCREEN" in warning_codes
    assert result["profiles"] == [result["profile"]]
    reloaded = ProfileStore(tmp_path).list()["profiles"][0]
    assert reloaded["identity"] == suspicious_identity
    assert reloaded["updatedAt"] == result["profile"]["updatedAt"]


def test_invalid_identity_update_does_not_modify_store(tmp_path):
    store = ProfileStore(tmp_path)
    profile = store.create("Research")["profile"]
    store_file = tmp_path / "profile-store" / "profiles.json"
    original_payload = store_file.read_text(encoding="utf-8")
    invalid_identity = with_identity_change(DEFAULT_REAL_IDENTITY, ["canvas", "mode"], "custom")

    with pytest.raises(SidecarError) as exc_info:
        store.update_identity(profile["id"], invalid_identity)

    assert_profile_error(exc_info, IDENTITY_UNSUPPORTED_MODE)
    assert store_file.read_text(encoding="utf-8") == original_payload
    assert ProfileStore(tmp_path).list()["profiles"] == [profile]


def test_fixed_server_proxy_persists_credentials_only_in_private_store_dict(tmp_path):
    store = ProfileStore(tmp_path)
    profile = store.create("Research")["profile"]
    proxy = {
        "proxyVersion": PROXY_VERSION,
        "mode": FIXED_SERVER_PROXY_MODE,
        "protocol": "http",
        "host": " proxy.example.invalid ",
        "port": 8080,
        "credentials": {
            "username": "proxy-user-sentinel",
            "password": "proxy-pass-sentinel",
        },
    }

    result = store.update_proxy(profile["id"], proxy)

    public_profile = result["profile"]
    assert result["profiles"] == [public_profile]
    assert public_profile["defaults"]["proxyMode"] == FIXED_SERVER_PROXY_MODE
    assert public_profile["proxy"] == {
        "proxyVersion": PROXY_VERSION,
        "mode": FIXED_SERVER_PROXY_MODE,
        "protocol": "http",
        "host": "proxy.example.invalid",
        "port": 8080,
        "credentialState": CREDENTIAL_STATE_CONFIGURED,
        "summary": "http://proxy.example.invalid:8080",
    }
    assert_public_profile_has_no_proxy_credentials(public_profile)

    store_payload = json.loads((tmp_path / "profile-store" / "profiles.json").read_text(encoding="utf-8"))
    stored_profile = store_payload["profiles"][0]
    assert stored_profile["proxy"] == {
        "proxyVersion": PROXY_VERSION,
        "mode": FIXED_SERVER_PROXY_MODE,
        "protocol": "http",
        "host": "proxy.example.invalid",
        "port": 8080,
        "credentials": {
            "username": "proxy-user-sentinel",
            "password": "proxy-pass-sentinel",
        },
    }
    without_credentials = copy.deepcopy(stored_profile)
    without_credentials["proxy"].pop("credentials")
    encoded_without_credentials = json.dumps(without_credentials, ensure_ascii=False, sort_keys=True)
    assert "proxy-user-sentinel" not in encoded_without_credentials
    assert "proxy-pass-sentinel" not in encoded_without_credentials
    assert ProfileStore(tmp_path).list()["profiles"] == [public_profile]


@pytest.mark.parametrize(
    ("proxy_draft", "expected_code"),
    [
        (
            {"proxyVersion": PROXY_VERSION, "mode": DIRECT_PROXY_MODE, "unexpected": True},
            PROXY_INVALID,
        ),
        (
            {"proxyVersion": PROXY_VERSION, "mode": "system"},
            PROXY_PAC_UNSUPPORTED,
        ),
        (
            {
                "proxyVersion": PROXY_VERSION,
                "mode": FIXED_SERVER_PROXY_MODE,
                "protocol": "http",
                "host": "proxy.example.invalid",
                "port": 8080,
                "credentials": {"username": "", "password": "proxy-pass-sentinel"},
            },
            PROXY_INVALID,
        ),
    ],
)
def test_invalid_proxy_update_does_not_modify_store(tmp_path, proxy_draft, expected_code):
    store = ProfileStore(tmp_path)
    profile = store.create("Research")["profile"]
    store_file = tmp_path / "profile-store" / "profiles.json"
    original_payload = store_file.read_text(encoding="utf-8")

    with pytest.raises(SidecarError) as exc_info:
        store.update_proxy(profile["id"], proxy_draft)

    assert_profile_error(exc_info, expected_code)
    assert store_file.read_text(encoding="utf-8") == original_payload
    assert ProfileStore(tmp_path).list()["profiles"] == [profile]


def test_update_proxy_rejects_missing_non_string_profile_id(tmp_path):
    store = ProfileStore(tmp_path)
    with pytest.raises(SidecarError) as exc_info:
        store.update_proxy("", default_proxy_config())

    assert_profile_error(exc_info, INVALID_REQUEST)


def test_apply_identity_preset_persists_curated_identity_without_warnings(tmp_path):
    store = ProfileStore(tmp_path)
    profile = store.create("Research")["profile"]

    result = store.apply_identity_preset(profile["id"], "macos-ventura-chrome-120")

    assert result["warnings"] == []
    assert result["profile"]["identity"] == curated_preset("macos-ventura-chrome-120")
    assert result["profile"]["identity"]["presetId"] == "macos-ventura-chrome-120"
    assert ProfileStore(tmp_path).list()["profiles"] == [result["profile"]]


@pytest.mark.parametrize("bad_profile_id", [None, 42, "", "   "])
def test_identity_update_methods_reject_missing_non_string_profile_ids(tmp_path, bad_profile_id):
    store = ProfileStore(tmp_path)
    with pytest.raises(SidecarError) as update_exc:
        store.update_identity(bad_profile_id, DEFAULT_REAL_IDENTITY)  # type: ignore[arg-type]
    assert_profile_error(update_exc, INVALID_REQUEST)

    with pytest.raises(SidecarError) as preset_exc:
        store.apply_identity_preset(bad_profile_id, "windows-10-chrome-120")  # type: ignore[arg-type]
    assert_profile_error(preset_exc, INVALID_REQUEST)


@pytest.mark.parametrize(
    "name",
    [
        "",
        "   ",
        "a" * 101,
        "bad/name",
        "bad\x1fcontrol",
        "Trailing.",
        "Trailing ",
        " Leading",
        "CON",
        "NUL.txt",
        "COM1",
    ],
)
def test_invalid_profile_names_raise_typed_error(tmp_path, name):
    with pytest.raises(SidecarError) as exc_info:
        ProfileStore(tmp_path).create(name)

    assert_profile_error(exc_info, PROFILE_INVALID_NAME)


def test_missing_non_string_name_is_invalid_request(tmp_path):
    with pytest.raises(SidecarError) as exc_info:
        ProfileStore(tmp_path).create(None)  # type: ignore[arg-type]

    assert_profile_error(exc_info, "INVALID_REQUEST")


def test_duplicate_names_are_case_insensitive_for_create_and_update(tmp_path):
    store = ProfileStore(tmp_path)
    original = store.create("Research")["profile"]
    other = store.create("Other")["profile"]

    with pytest.raises(SidecarError) as create_exc:
        store.create("research")
    assert_profile_error(create_exc, PROFILE_DUPLICATE_NAME)

    with pytest.raises(SidecarError) as update_exc:
        store.update(other["id"], original["name"].upper())
    assert_profile_error(update_exc, PROFILE_DUPLICATE_NAME)


def test_update_unknown_profile_returns_not_found(tmp_path):
    with pytest.raises(SidecarError) as exc_info:
        ProfileStore(tmp_path).update("missing-id", "Renamed")

    assert_profile_error(exc_info, PROFILE_NOT_FOUND)


def test_delete_unknown_profile_returns_not_found(tmp_path):
    with pytest.raises(SidecarError) as exc_info:
        ProfileStore(tmp_path).delete("missing-id")

    assert_profile_error(exc_info, PROFILE_NOT_FOUND)


def test_delete_moves_the_profile_to_the_trash_and_keeps_its_browser_data(tmp_path):
    store = ProfileStore(tmp_path)
    profile = store.create("Disposable")["profile"]
    user_data_dir = Path(tmp_path, profile["storage"]["userDataDir"])
    marker = user_data_dir / "Session Storage" / "keep.txt"
    marker.parent.mkdir(parents=True)
    marker.write_text("browser-data", encoding="utf-8")

    result = store.delete(profile["id"])

    # Gone from the library the user browses, but not gone.
    assert result["profiles"] == []
    assert result["count"] == 0
    assert ProfileStore(tmp_path).list()["profiles"] == []
    assert marker.read_text(encoding="utf-8") == "browser-data"

    trash = ProfileStore(tmp_path).list_trash()
    assert [entry["id"] for entry in trash["profiles"]] == [profile["id"]]
    assert trash["profiles"][0]["lifecycle"]["deletedAt"].endswith("Z")


def test_restore_brings_a_trashed_profile_back_with_its_data(tmp_path):
    store = ProfileStore(tmp_path)
    profile = store.create("Recoverable")["profile"]
    store.delete(profile["id"])

    restored = store.restore(profile["id"])["profile"]

    assert restored["id"] == profile["id"]
    assert restored["name"] == "Recoverable"
    assert restored["lifecycle"]["deletedAt"] is None
    assert ProfileStore(tmp_path).list_trash()["count"] == 0


def test_restore_renames_when_the_name_was_taken_while_trashed(tmp_path):
    store = ProfileStore(tmp_path)
    original = store.create("Client A")["profile"]
    store.delete(original["id"])
    store.create("Client A")

    restored = store.restore(original["id"])["profile"]

    assert restored["id"] == original["id"]
    assert restored["name"] != "Client A"
    assert restored["name"].startswith("Client A")
    assert len(ProfileStore(tmp_path).list()["profiles"]) == 2


def test_a_trashed_name_stops_reserving_itself(tmp_path):
    # Otherwise deleting "Client A" would block ever creating one again.
    store = ProfileStore(tmp_path)
    first = store.create("Client A")["profile"]
    store.delete(first["id"])

    second = store.create("Client A")["profile"]

    assert second["id"] != first["id"]


def test_purge_requires_the_profile_to_be_in_the_trash_first(tmp_path):
    store = ProfileStore(tmp_path)
    profile = store.create("Still Live")["profile"]

    with pytest.raises(SidecarError) as exc_info:
        store.purge(profile["id"])

    assert_profile_error(exc_info, INVALID_REQUEST)


def test_purge_drops_the_record_permanently(tmp_path):
    store = ProfileStore(tmp_path)
    profile = store.create("Disposable")["profile"]
    store.delete(profile["id"])

    store.purge(profile["id"])

    assert ProfileStore(tmp_path).list_trash()["count"] == 0
    assert ProfileStore(tmp_path).list()["profiles"] == []


@pytest.mark.parametrize(
    "payload",
    [
        "{not-json",
        json.dumps({"storeVersion": STORE_VERSION, "profiles": "not-a-list"}),
        json.dumps({"storeVersion": "3", "profiles": []}),
        json.dumps({"storeVersion": STORE_VERSION, "profiles": [{"id": "not-a-uuid"}]}),
    ],
)
def test_corrupt_profiles_json_raises_typed_error_without_resetting(tmp_path, payload):
    store_file = Path(tmp_path, "profile-store", "profiles.json")
    store_file.parent.mkdir(parents=True)
    store_file.write_text(payload, encoding="utf-8")

    with pytest.raises(SidecarError) as exc_info:
        ProfileStore(tmp_path).list()

    assert_profile_error(exc_info, PROFILE_STORE_CORRUPT)
    assert store_file.read_text(encoding="utf-8") == payload


def test_write_failure_returns_typed_profile_store_write_error(tmp_path, monkeypatch):
    def fail_replace(source, destination):
        raise OSError("simulated replace failure")

    monkeypatch.setattr("theprivator_sidecar.profiles.os.replace", fail_replace)

    with pytest.raises(SidecarError) as exc_info:
        ProfileStore(tmp_path).create("Cannot Save")

    assert_profile_error(exc_info, PROFILE_STORE_WRITE_FAILED)


def test_delete_write_failure_returns_delete_failed_error(tmp_path, monkeypatch):
    store = ProfileStore(tmp_path)
    profile = store.create("Cannot Delete")["profile"]

    def fail_replace(source, destination):
        raise OSError("simulated replace failure")

    monkeypatch.setattr("theprivator_sidecar.profiles.os.replace", fail_replace)

    with pytest.raises(SidecarError) as exc_info:
        store.delete(profile["id"])

    assert_profile_error(exc_info, PROFILE_DELETE_FAILED)


@pytest.mark.skipif(os.name != "posix", reason="POSIX mode bits are not meaningful on this platform")
def test_store_file_is_not_readable_by_other_local_accounts(tmp_path):
    """profiles.json holds proxy credentials in the clear, so it must stay 0600."""
    store = ProfileStore(tmp_path)
    store.create("Has Credentials")

    store_file = tmp_path / "profile-store" / "profiles.json"
    assert stat.S_IMODE(store_file.stat().st_mode) == 0o600


@pytest.mark.skipif(os.name != "posix", reason="POSIX mode bits are not meaningful on this platform")
def test_store_file_written_before_the_mode_was_enforced_is_narrowed_on_read(tmp_path):
    """A store created by an older build stays 0644 until something narrows it."""
    store = ProfileStore(tmp_path)
    store.create("Legacy Store")

    store_file = tmp_path / "profile-store" / "profiles.json"
    os.chmod(store_file, 0o644)

    ProfileStore(tmp_path).list()

    assert stat.S_IMODE(store_file.stat().st_mode) == 0o600


@pytest.mark.skipif(os.name != "posix", reason="POSIX mode bits are not meaningful on this platform")
def test_store_rewrite_does_not_widen_the_mode(tmp_path):
    """os.replace swaps inodes, so every write must carry the restricted mode."""
    store = ProfileStore(tmp_path)
    profile = store.create("First")["profile"]
    store.update(profile["id"], "Renamed")

    store_file = tmp_path / "profile-store" / "profiles.json"
    assert stat.S_IMODE(store_file.stat().st_mode) == 0o600


def test_firefox_engine_profile_round_trips_through_the_store(tmp_path):
    from theprivator_sidecar.engines import ENGINE_FIREFOX

    stored = ProfileRecord.create("Fox").to_store_dict()
    stored["engine"] = ENGINE_FIREFOX
    stored["defaults"]["browser"] = ENGINE_FIREFOX
    parsed = ProfileRecord.from_dict(stored)
    assert parsed.engine == ENGINE_FIREFOX
    assert parsed.defaults.browser == ENGINE_FIREFOX

    (tmp_path / "profile-store").mkdir()
    (tmp_path / "profile-store" / "profiles.json").write_text(
        json.dumps({"storeVersion": 5, "profiles": [stored]}), encoding="utf-8"
    )
    listing = ProfileStore(tmp_path).list()
    assert listing["count"] == 1
    assert listing["profiles"][0]["engine"] == ENGINE_FIREFOX
    assert listing["profiles"][0]["defaults"]["browser"] == ENGINE_FIREFOX

    tampered = copy.deepcopy(stored)
    tampered["defaults"]["browser"] = "chromium"
    with pytest.raises(SidecarError) as exc_info:
        ProfileRecord.from_dict(tampered)
    assert exc_info.value.code == PROFILE_STORE_CORRUPT


def test_lock_clears_interrupted_restore_plaintext(tmp_path):
    from theprivator_sidecar import vault

    ProfileStore(tmp_path).create("Secret")
    (tmp_path / "sync-state.json").write_text('{"private": true}', encoding="utf-8")
    assert vault.command(tmp_path, "enable", {"password": "secret123"})["locked"]
    unlocked = vault.command(tmp_path, "unlock", {"password": "secret123"})

    stage = tmp_path / ".vault-restore"
    stage.mkdir(mode=0o700)
    (stage / "profile-store").mkdir(mode=0o700)
    (stage / "profile-store" / "profiles.json").write_text(
        '{"plaintext": "secret-value"}', encoding="utf-8"
    )
    assert vault.status(tmp_path)["recoveryRequired"] is True

    locked = vault.command(tmp_path, "lock", {"sessionKey": unlocked["sessionKey"]})
    assert locked == {"enabled": True, "locked": True, "recoveryRequired": False}
    assert not stage.exists()
    assert b"secret-value" not in (tmp_path / "vault.bin").read_bytes()


@pytest.mark.parametrize(
    "params",
    [{}, {"sessionKey": None}, {"sessionKey": 123}, {"sessionKey": "not-base64!"}],
)
def test_vault_lock_rejects_missing_session_key_as_vault_locked(tmp_path, params):
    from theprivator_sidecar import vault

    ProfileStore(tmp_path).create("Secret")
    vault.command(tmp_path, "enable", {"password": "secret123"})
    with pytest.raises(SidecarError) as exc_info:
        vault.command(tmp_path, "lock", params)
    assert exc_info.value.code == "VAULT_LOCKED"


def test_vault_restore_preserves_plaintext_when_replace_fails(tmp_path, monkeypatch):
    from theprivator_sidecar import vault

    ProfileStore(tmp_path).create("Secret")
    (tmp_path / "sync-state.json").write_text("archived", encoding="utf-8")
    vault.command(tmp_path, "enable", {"password": "secret123"})
    # Residual plaintext left by an interrupted seal/unlock cycle.
    (tmp_path / "sync-state.json").write_text("keep-me", encoding="utf-8")
    real_replace = vault.os.replace

    def fail_commit(source, destination, *args, **kwargs):
        origin, target = Path(source), Path(destination)
        if origin.parent == tmp_path / ".vault-restore" and target == tmp_path / "sync-state.json":
            raise OSError("simulated replace failure")
        return real_replace(source, destination, *args, **kwargs)

    monkeypatch.setattr(vault.os, "replace", fail_commit)
    with pytest.raises(SidecarError):
        vault.command(tmp_path, "unlock", {"password": "secret123"})
    assert (tmp_path / "sync-state.json").read_text(encoding="utf-8") == "keep-me"
    assert vault.read_config(tmp_path)["phase"] == "sealed"
    assert not (tmp_path / ".vault-restore").exists()

    monkeypatch.undo()
    unlocked = vault.command(tmp_path, "unlock", {"password": "secret123"})
    assert unlocked["locked"] is False
    assert (tmp_path / "sync-state.json").read_text(encoding="utf-8") == "archived"


def test_vault_restore_retry_keeps_backup_plaintext_when_the_retry_fails(tmp_path, monkeypatch):
    from theprivator_sidecar import vault

    ProfileStore(tmp_path).create("Secret")
    (tmp_path / "sync-state.json").write_text("original", encoding="utf-8")
    vault.command(tmp_path, "enable", {"password": "secret123"})
    # Residual plaintext like the one a failed rollback leaves behind.
    (tmp_path / "profile-store").mkdir(mode=0o700)
    (tmp_path / "profile-store" / "profiles.json").write_text("keep-me", encoding="utf-8")
    (tmp_path / "sync-state.json").write_text("keep-me", encoding="utf-8")
    real_replace = vault.os.replace

    def fail_every_plaintext_move(source, destination, *args, **kwargs):
        if Path(destination).parent == tmp_path:
            raise OSError("simulated replace failure")
        return real_replace(source, destination, *args, **kwargs)

    monkeypatch.setattr(vault.os, "replace", fail_every_plaintext_move)
    # First restore: every move into the store fails, and so does the rollback,
    # so the backup stays behind as the only remaining plaintext.
    with pytest.raises(SidecarError):
        vault.command(tmp_path, "unlock", {"password": "secret123"})
    backup = tmp_path / ".vault-restore-previous"
    assert backup.exists()
    assert (backup / "profile-store" / "profiles.json").read_text(encoding="utf-8") == "keep-me"
    assert (backup / "sync-state.json").read_text(encoding="utf-8") == "keep-me"
    assert vault.status(tmp_path)["recoveryRequired"] is True

    # Retrying must refuse to start while the backup cannot be merged, and it
    # must never delete the backup first: the old code wiped the only copy at
    # the entry and then lost it for good when this restore failed again.
    with pytest.raises(SidecarError):
        vault.command(tmp_path, "unlock", {"password": "secret123"})
    assert backup.exists()
    assert (backup / "profile-store" / "profiles.json").read_text(encoding="utf-8") == "keep-me"
    assert (backup / "sync-state.json").read_text(encoding="utf-8") == "keep-me"
    assert vault.status(tmp_path)["recoveryRequired"] is True


def test_vault_restore_retry_merges_residual_backup_into_restored_data(tmp_path, monkeypatch):
    from theprivator_sidecar import vault

    ProfileStore(tmp_path).create("Secret")
    (tmp_path / "sync-state.json").write_text("original", encoding="utf-8")
    snapshot = (tmp_path / "profile-store" / "profiles.json").read_text(encoding="utf-8")
    vault.command(tmp_path, "enable", {"password": "secret123"})
    (tmp_path / "profile-store").mkdir(mode=0o700)
    (tmp_path / "profile-store" / "profiles.json").write_text("keep-me", encoding="utf-8")
    (tmp_path / "sync-state.json").write_text("keep-me", encoding="utf-8")
    real_replace = vault.os.replace

    def fail_every_plaintext_move(source, destination, *args, **kwargs):
        if Path(destination).parent == tmp_path:
            raise OSError("simulated replace failure")
        return real_replace(source, destination, *args, **kwargs)

    monkeypatch.setattr(vault.os, "replace", fail_every_plaintext_move)
    with pytest.raises(SidecarError):
        vault.command(tmp_path, "unlock", {"password": "secret123"})
    backup = tmp_path / ".vault-restore-previous"
    assert backup.exists()

    # The retry folds the leftover backup back in and completes, so the final
    # data matches the committed snapshot and no backup is left behind.
    monkeypatch.undo()
    unlocked = vault.command(tmp_path, "unlock", {"password": "secret123"})
    assert unlocked["locked"] is False
    assert (tmp_path / "profile-store" / "profiles.json").read_text(encoding="utf-8") == snapshot
    assert (tmp_path / "sync-state.json").read_text(encoding="utf-8") == "original"
    assert not backup.exists()
    assert not (tmp_path / ".vault-restore").exists()
    assert vault.read_config(tmp_path)["phase"] == "active"


def test_write_profiles_fsyncs_the_store_directory(tmp_path, monkeypatch):
    from theprivator_sidecar import profiles as profile_module

    calls = []
    monkeypatch.setattr(profile_module, "sync_directory", lambda path: calls.append(Path(path)))
    store = ProfileStore(tmp_path)
    profile = store.create("Durable")["profile"]
    calls.clear()
    store.update(profile["id"], "Renamed")
    assert calls == [tmp_path / "profile-store"]


def test_local_device_id_is_atomic_and_stable_across_concurrent_readers(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from theprivator_sidecar import profiles as profile_module

    monkeypatch.setattr(profile_module, "_DEVICE_ID_CACHE", {})
    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(lambda _: profile_module.local_device_id(tmp_path), range(4)))
    assert len(set(ids)) == 1
    assert profile_module.is_uuid(ids[0])

    device_file = tmp_path / "profile-store" / "device.json"
    assert json.loads(device_file.read_text(encoding="utf-8"))["deviceId"] == ids[0]
    if os.name == "posix":
        assert stat.S_IMODE(device_file.stat().st_mode) == 0o600
    assert not list(device_file.parent.glob(".*.tmp"))

    monkeypatch.setattr(profile_module, "_DEVICE_ID_CACHE", {})
    assert profile_module.local_device_id(tmp_path) == ids[0]


def test_local_device_id_replace_failure_leaves_no_torn_file(tmp_path, monkeypatch):
    from theprivator_sidecar import profiles as profile_module

    monkeypatch.setattr(profile_module, "_DEVICE_ID_CACHE", {})
    monkeypatch.setattr(
        profile_module.os,
        "replace",
        lambda source, destination: (_ for _ in ()).throw(OSError("simulated failure")),
    )
    assert profile_module.is_uuid(profile_module.local_device_id(tmp_path))
    device_file = tmp_path / "profile-store" / "device.json"
    assert not device_file.exists()
    assert not list(device_file.parent.glob(".*.tmp"))
