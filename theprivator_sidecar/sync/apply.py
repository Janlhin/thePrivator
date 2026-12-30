"""Turning a decision into a change on this device's disk.

Everything here writes. The rules it follows exist because the failure mode is
not "sync did not work" but "the profile I was logged into is gone":

* Browsing data is **moved**, never deleted. A pull that replaces a profile
  first renames the existing user-data directory into ``conflicts/``. If the
  user picked the wrong side, the session they lost is still on the disk.
* A pull that fails part-way leaves the profile it was replacing intact. The
  new data is staged first and only swapped in once it is complete, and any
  failure restores both the previous record (with its original revision) and
  the set-aside browsing data.
* Nothing is applied to a profile whose browser is running. Pulling the
  user-data directory out from under a live Chromium corrupts it.
"""

from __future__ import annotations

import shutil
import tempfile
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Optional

from .. import chromium
from ..launch_args import validate_user_launch_args
from ..profile_package import (
    PACKAGE_KIND_SYNC,
    export_profile_package,
    read_sync_package,
)
from ..profiles import (
    ProfileStore,
    derive_defaults,
    normalize_organization,
    normalize_profile_identity,
    normalize_profile_launch,
    unique_profile_name,
    utc_now_iso,
)
from ..protocol import JsonObject, SidecarError
from ..proxy import normalize_proxy_config

SYNC_PROFILE_BUSY = "SYNC_PROFILE_BUSY"
SYNC_PAYLOAD_INVALID = "SYNC_PAYLOAD_INVALID"

CONFLICTS_DIR = "conflicts"


@dataclass(frozen=True)
class ApplyOutcome:
    profile_id: str
    name: str
    action: str
    kept_copy_at: Optional[str]

    def as_dict(self) -> JsonObject:
        return {
            "profileId": self.profile_id,
            "name": self.name,
            "action": self.action,
            # A relative name, never a path: the redaction perimeter treats an
            # absolute path as a leak, and the user only needs to know a copy
            # exists and what it is called.
            "keptCopyAs": self.kept_copy_at,
        }


def refuse_if_running(store_root: Path | str, profile_id: str) -> None:
    """Refuse to touch a profile whose browser is live.

    Replacing a running profile's user-data directory corrupts the running
    Chromium's databases, and the damage shows up minutes later as a browser
    that will not start.
    """
    status = chromium.status(store_root)
    running = {entry["profileId"] for entry in status.get("profiles", [])}
    if profile_id in running:
        raise SidecarError(
            code=SYNC_PROFILE_BUSY,
            message="Stop this profile's browser before syncing it.",
        )


def set_aside_user_data(store_root: Path | str, profile: Any) -> Optional[str]:
    """Move a profile's browsing data into conflicts/ and report the new name.

    Moved rather than copied: a profile directory is routinely hundreds of
    megabytes, and a copy would double the disk cost of every conflict on a
    machine that may be short of space in the first place.
    """
    source = Path(chromium.resolve_user_data_path(store_root, profile))
    if not source.exists():
        return None

    conflicts = Path(store_root) / CONFLICTS_DIR
    conflicts.mkdir(parents=True, exist_ok=True)
    # A timestamp alone is not unique: two conflicts on the same profile inside
    # one millisecond would land on the same name, and shutil.move onto an
    # existing directory nests rather than replaces -- losing the copy this rail
    # exists to keep.
    stamp = utc_now_iso().replace(":", "").replace("-", "").replace(".", "")
    target_name = f"{profile.id}-{stamp}-{uuid.uuid4().hex[:6]}"
    target = conflicts / target_name
    try:
        shutil.move(str(source), str(target))
    except OSError as error:
        raise SidecarError(
            code=SYNC_PAYLOAD_INVALID,
            message=f"The existing browsing data could not be set aside: {error.strerror or 'unknown error'}.",
        ) from error
    return target_name


def apply_pull(
    store_root: Path | str,
    payload: bytes,
    *,
    keep_local_copy: bool,
    as_new_profile: bool = False,
    expected_profile_id: Optional[str] = None,
    trashed: Optional[bool] = None,
    deleted_at: Optional[str] = None,
    updated_at: Optional[str] = None,
) -> ApplyOutcome:
    """Bring a remote payload onto this device.

    The payload names the profile it belongs to, so an existing local record is
    replaced in place rather than duplicated -- which is what keeps the same
    profile the same profile across machines. ``expected_profile_id`` binds the
    payload to the profile the caller asked for; ``trashed`` carries the remote
    lifecycle state, which the payload archive does not contain.
    """
    with tempfile.TemporaryDirectory(prefix="theprivator-sync-pull-") as staging:
        return _apply_pull_staged(
            store_root,
            payload,
            Path(staging),
            keep_local_copy=keep_local_copy,
            as_new_profile=as_new_profile,
            expected_profile_id=expected_profile_id,
            trashed=trashed,
            deleted_at=deleted_at,
            updated_at=updated_at,
        )


def _apply_pull_staged(
    store_root: Path | str,
    payload: bytes,
    staging: Path,
    *,
    keep_local_copy: bool,
    as_new_profile: bool,
    expected_profile_id: Optional[str],
    trashed: Optional[bool],
    deleted_at: Optional[str],
    updated_at: Optional[str],
) -> ApplyOutcome:
    package = read_sync_package(payload, staging)
    if package.kind != PACKAGE_KIND_SYNC:
        raise SidecarError(
            code=SYNC_PAYLOAD_INVALID,
            message="That payload is a portable package, not a sync payload.",
        )

    store = ProfileStore(store_root)
    profile_id = package.sync["profileId"]
    if expected_profile_id is not None and profile_id != expected_profile_id:
        raise SidecarError(
            code=SYNC_PAYLOAD_INVALID,
            message="The payload belongs to a different profile.",
        )
    existing = _find(store, profile_id)

    if existing is not None and not as_new_profile:
        refuse_if_running(store_root, profile_id)

    # Stage the incoming bytes in a sibling of the profile directories so the
    # final move is a same-filesystem rename and a failed restore cannot leave
    # the live user-data directory half written.
    staged_data = _make_local_staging_dir(store_root)
    try:
        if as_new_profile or existing is None:
            preferred = (
                f"{package.profile_name} (from another device)" if as_new_profile else package.profile_name
            )
            name = unique_profile_name(store.records(), preferred)
            created = store.create_synced_profile(
                name,
                identity=package.identity,
                proxy=package.proxy,
                profile_id=None if as_new_profile else profile_id,
                organization=package.sync["organization"],
                launch=package.sync["launch"],
                revision=package.sync["revision"],
            )
            record = store.get(created["profile"]["id"])
            if trashed is not None or updated_at is not None:
                lifecycle = dict(record.lifecycle)
                if trashed is not None:
                    lifecycle["deletedAt"] = (deleted_at or utc_now_iso()) if trashed else None
                record = replace(
                    record,
                    lifecycle=lifecycle,
                    updatedAt=updated_at or record.updatedAt,
                )
                _write_record_atomically(store, record)
            try:
                package.restore_into(staged_data)
                _install_user_data(store_root, record, staged_data)
            except Exception:
                _discard_created_profile(store, store_root, record)
                raise
            return ApplyOutcome(
                profile_id=record.id,
                name=record.name,
                action="created",
                kept_copy_at=None,
            )

        previous = store.get(profile_id)
        kept_as: Optional[str] = None
        try:
            package.restore_into(staged_data)
            name = package.profile_name
            if name != previous.name:
                name = unique_profile_name(
                    store.records(),
                    package.profile_name,
                    exclude_ids=frozenset({profile_id}),
                )
            target = _merged_record(
                previous,
                package,
                name=name,
                trashed=trashed,
                deleted_at=deleted_at,
                updated_at=updated_at,
            )
            # Always set aside first: even when the caller does not want a
            # conflict copy kept, the original bytes are the only rollback
            # available if the swap fails.
            kept_as = set_aside_user_data(store_root, previous)
            _write_record_atomically(store, target)
            _install_user_data(store_root, target, staged_data)
        except Exception:
            _restore_metadata(store, profile_id, previous)
            if kept_as is not None:
                _restore_set_aside_user_data(store_root, previous, kept_as)
            raise
        if kept_as is not None and not keep_local_copy:
            shutil.rmtree(Path(store_root) / CONFLICTS_DIR / kept_as, ignore_errors=True)
            kept_as = None
        return ApplyOutcome(profile_id=target.id, name=target.name, action="updated", kept_copy_at=kept_as)
    finally:
        shutil.rmtree(staged_data, ignore_errors=True)


def build_push_payload(store_root: Path | str, profile_id: str) -> bytes:
    """Package one profile for upload.

    This is the existing export path with the sync discriminator set, so the
    ten-phase validator, the zip-bomb ceilings, the per-file checksums and the
    credential stripping all apply unchanged. A sync payload is not a special
    kind of archive that skips the checks.
    """
    with tempfile.TemporaryDirectory(prefix="theprivator-sync-push-") as temp_root:
        destination = Path(temp_root) / "payload.tpkg"
        export_profile_package(store_root, profile_id, destination, kind=PACKAGE_KIND_SYNC)
        return destination.read_bytes()


def _find(store: ProfileStore, profile_id: str):
    for profile in store.list()["profiles"]:
        if profile["id"] == profile_id:
            return store.get(profile_id)
    return None


def _make_local_staging_dir(store_root: Path | str) -> Path:
    root = Path(store_root)
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=".sync-pull-data-", dir=str(root)))


def _install_user_data(store_root: Path | str, record: Any, staged_data: Path) -> None:
    destination = Path(chromium.resolve_user_data_path(store_root, record))
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        shutil.rmtree(destination)
    shutil.move(str(staged_data), str(destination))


def _merged_record(
    previous: Any,
    package: Any,
    *,
    name: str,
    trashed: Optional[bool],
    deleted_at: Optional[str],
    updated_at: Optional[str],
) -> Any:
    """Build the pulled record without going through ``ProfileRecord._evolve``.

    The remote payload already carries its revision; re-deriving it locally
    would bump the revision and make every successful pull look like a fresh
    local edit.
    """
    identity = normalize_profile_identity(package.identity)
    proxy = normalize_proxy_config(package.proxy)
    organization = normalize_organization(package.sync["organization"])
    launch = normalize_profile_launch(package.sync["launch"])
    validate_user_launch_args(launch.get("args"))

    lifecycle = dict(previous.lifecycle)
    if trashed is not None:
        lifecycle["deletedAt"] = (deleted_at or utc_now_iso()) if trashed else None
    sync = dict(previous.sync)
    sync["revision"] = int(package.sync["revision"])
    sync["updatedBy"] = str(package.sync.get("deviceId") or sync.get("updatedBy", ""))

    return replace(
        previous,
        name=name,
        identity=identity,
        proxy=proxy,
        proxyRevision=uuid.uuid4().hex if proxy != previous.proxy else previous.proxyRevision,
        organization=organization,
        launch=launch,
        lifecycle=lifecycle,
        sync=sync,
        updatedAt=updated_at or previous.updatedAt,
        defaults=derive_defaults(proxy=proxy, identity=identity, launch=launch, engine=previous.engine),
    )


def _write_record_atomically(store: ProfileStore, replacement: Any) -> None:
    """Persist one complete record in a single atomic store write."""
    profiles = store._read_profiles()
    if not any(profile.id == replacement.id for profile in profiles):
        raise SidecarError(
            code=SYNC_PAYLOAD_INVALID,
            message="The profile record disappeared during the pull.",
        )
    updated = [replacement if profile.id == replacement.id else profile for profile in profiles]
    store._write_profiles(updated)


def _restore_set_aside_user_data(store_root: Path | str, profile: Any, kept_as: str) -> None:
    """Move the original browsing data back out of conflicts/ after a failure."""
    source = Path(chromium.resolve_user_data_path(store_root, profile))
    kept = Path(store_root) / CONFLICTS_DIR / kept_as
    if not kept.exists():
        return
    try:
        if source.exists():
            shutil.rmtree(source)
        shutil.move(str(kept), str(source))
    except OSError as error:
        raise SidecarError(
            code=SYNC_PAYLOAD_INVALID,
            message=f"The original browsing data could not be restored: {error.strerror or 'unknown error'}.",
        ) from error


def _discard_created_profile(store: ProfileStore, store_root: Path | str, record: Any) -> None:
    """Best-effort undo for a freshly created profile whose bytes never landed."""
    try:
        shutil.rmtree(Path(chromium.resolve_user_data_path(store_root, record)), ignore_errors=True)
    except Exception:  # pragma: no cover - rollback must not mask the original error
        pass
    try:
        if not record.is_trashed:
            store.delete(record.id)
        store.purge(record.id)
    except SidecarError:  # pragma: no cover - a stuck trashed record is purgable later
        pass


def _restore_metadata(store: ProfileStore, profile_id: str, previous: Any) -> None:
    """Put the complete previous record back in one atomic write.

    Calling the individual ``store.update_*`` methods went through
    ``_evolve()``, which bumped ``sync.revision`` on every field and swallowed
    per-field errors -- turning one failed pull into a permanently conflicted
    local record. Writing ``previous`` verbatim keeps its original revision,
    ``updatedAt`` and every field, and propagates any write failure.
    """
    _write_record_atomically(store, previous)
