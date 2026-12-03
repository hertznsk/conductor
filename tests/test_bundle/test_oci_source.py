"""Exercise source selection against real imported archives and persisted receipts."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from typing import Final

import pytest

from conductor.bundle import oci_receipts, oci_remote, store
from conductor.bundle.errors import BundleError
from conductor.bundle.model import BundleEntry, BundleManifest, compute_bundle_digest
from conductor.bundle.oci import (
    OciBinding,
    OciConfig,
    OciFormatError,
    OciReference,
    prepare_oci_config,
)
from conductor.bundle.oci_source import resolve_oci_source, restore_oci_source
from conductor.bundle.store import bundle_store_base, publish_bundle

TAG: Final = "oci://registry.example/team/run:Live"
ENTRY: Final = "tree/nonstandard/start.yaml"
REPO: Final = TAG.removesuffix(":Live")


def digest(raw: bytes) -> str:
    return f"sha256:{sha256(raw).hexdigest()}"


def artifact(marker: str) -> oci_remote.PulledBundle:
    payload = b"name: sample\n"
    entries = (
        BundleEntry(
            logical_path=ENTRY,
            kind="file",
            size=len(payload),
            digest=digest(payload),
            executable=False,
            link_target=None,
            origin_kind="workflow",
            origin_detail="workflow:root",
        ),
    )
    manifest = BundleManifest(
        version=1,
        bundle_digest=compute_bundle_digest(entries, {}, {}),
        entries=entries,
        skills_topology={},
        plugins_topology={},
    )
    binding = OciBinding(
        kind="workflow", owner=ENTRY, ref_digest=digest(marker.encode()), targets=(ENTRY,)
    )
    config, raw = prepare_oci_config(manifest, (binding,))
    published = publish_bundle(manifest, {ENTRY: payload}, {})
    return oci_remote.PulledBundle(digest(raw), config, published / "bundle.tar.gz")


@pytest.fixture
def registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[oci_remote.PulledBundle, oci_remote.PulledBundle, list[str]]:
    monkeypatch.setenv("CONDUCTOR_HOME", str(tmp_path / "producer"))
    a, b = artifact("a"), artifact("b")
    monkeypatch.setenv("CONDUCTOR_HOME", str(tmp_path / "consumer"))
    calls: list[str] = []

    def connect(
        self: oci_remote.OciRemote, reference: OciReference, auth: oci_remote.AuthBackend
    ) -> None:
        calls.append(str(reference))

    @contextmanager
    def pull(self: oci_remote.OciRemote) -> Iterator[oci_remote.PulledBundle]:
        assert calls[-1] in (TAG, f"{REPO}@{a.manifest_digest}")
        yield a

    monkeypatch.setattr(oci_remote.OciRemote, "__init__", connect)
    monkeypatch.setattr(oci_remote.OciRemote, "pull", pull)
    return a, b, calls


type RegistryFixture = tuple[oci_remote.PulledBundle, oci_remote.PulledBundle, list[str]]


def test_online_tag_keeps_its_pin_after_pointer_moves(
    registry: RegistryFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Requirement: an online attempt owns its returned M, even when B is shared.
    a, b, calls = registry
    original = oci_receipts.record_receipt

    def move_tag(
        reference: OciReference,
        manifest_digest: str,
        config: OciConfig,
        *,
        auth: oci_remote.AuthBackend,
    ) -> oci_receipts.OciReceipt:
        result = original(reference, manifest_digest, config, auth=auth)
        original(reference, b.manifest_digest, b.config, auth=auth)
        return result

    monkeypatch.setattr("conductor.bundle.oci_source.record_receipt", move_tag)
    authored = TAG.replace("registry.example", "REGISTRY.example:443")
    source = resolve_oci_source(authored)
    assert source.identity.authored_ref == authored
    assert source.identity.pinned_ref == f"{REPO}@{a.manifest_digest}"
    assert source.identity.bundle_digest == a.config.bundle_digest
    assert source.identity.entrypoint == ENTRY
    assert (source.store_path / ENTRY).read_bytes() == b"name: sample\n"
    assert resolve_oci_source(TAG, offline=True).bindings == b.config.bindings
    assert restore_oci_source(source.identity) == source
    assert source.bindings == a.config.bindings
    assert calls == [TAG]

    @contextmanager
    def fail_pull(self: oci_remote.OciRemote) -> Iterator[oci_remote.PulledBundle]:
        yield from ()
        raise oci_remote.OciRemoteError("Registry unavailable")

    monkeypatch.setattr(oci_remote.OciRemote, "pull", fail_pull)
    with pytest.raises(oci_remote.OciRemoteError, match="Registry unavailable"):
        resolve_oci_source(TAG)
    assert calls == [TAG, TAG]


@pytest.mark.parametrize("directory_exists", [False, True])
def test_fresh_digest_pulls_only_on_receipt_absence(
    registry: RegistryFixture, directory_exists: bool
) -> None:
    # Requirement: an offline miss advises the exact pin; a fresh digest fetches it once.
    a, _, calls = registry
    if directory_exists:
        (bundle_store_base() / "oci-receipts").mkdir(parents=True)
    pin = f"{REPO}@{a.manifest_digest}"
    with pytest.raises(oci_receipts.OciReceiptMissing, match="bundle pull") as failure:
        resolve_oci_source(pin, offline=True)
    assert pin in str(failure.value)
    assert calls == []
    source = resolve_oci_source(pin)
    assert source.identity.pinned_ref == pin
    assert source.identity.entrypoint == ENTRY
    assert resolve_oci_source(pin) == source
    assert calls == [pin]


@pytest.mark.parametrize("damage", ["malformed", "wrong-m", "vanished", "missing-cas", "bad-cas"])
def test_existing_receipt_failure_never_pulls(
    registry: RegistryFixture, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    # Requirement: damage after the record lookup is not a cache miss the network may repair.
    _, _, calls = registry
    source = resolve_oci_source(TAG)
    pin = source.identity.pinned_ref
    receipt = bundle_store_base() / "oci-receipts" / f"{sha256(pin.encode()).hexdigest()}.json"
    if damage == "malformed":
        receipt.write_bytes(b'{"version":"synthetic secret","ref":42}')
    if damage == "wrong-m":
        receipt.write_text(
            receipt.read_text(encoding="utf-8").replace(pin, f"{REPO}@{digest(b'wrong')}"),
            encoding="utf-8",
        )
    if damage == "vanished":
        plain_stat = store._plain_stat

        def race(path: Path) -> os.stat_result:
            info = plain_stat(path)
            if path == receipt:
                path.rename(path.with_suffix(".during-open"))
            return info

        monkeypatch.setattr(store, "_plain_stat", race)
    if damage == "missing-cas":
        source.store_path.rename(source.store_path.with_name("moved"))
    if damage == "bad-cas":
        (source.store_path / ENTRY).write_bytes(b"damaged")
    actions = [lambda: resolve_oci_source(pin)]
    if damage != "vanished":
        actions.append(lambda: restore_oci_source(source.identity))
    for action in actions:
        with pytest.raises(BundleError) as failure:
            action()
        assert not isinstance(failure.value, oci_receipts.OciReceiptMissing)
        assert "synthetic secret" not in str(failure.value)
    assert calls == [TAG]


def test_strict_restore_refuses_identity_mismatch_without_network(
    registry: RegistryFixture,
) -> None:
    # Requirement: checkpoint identity is a constraint, never a hint to reacquire the source.
    _, _, calls = registry
    source = resolve_oci_source(TAG)
    identity = source.identity
    for changed in (
        replace(identity, bundle_digest=digest(b"wrong B")),
        replace(identity, entrypoint="tree/unrelated.yaml"),
        replace(identity, authored_ref=f"{REPO}@{digest(b'wrong M')}"),
    ):
        with pytest.raises(oci_receipts.OciReceiptError, match="do not match|does not match"):
            restore_oci_source(changed)
    with pytest.raises(OciFormatError, match="immutable"):
        restore_oci_source(replace(identity, pinned_ref=TAG))
    absent_pin = f"{REPO}@{digest(b'absent M')}"
    with pytest.raises(oci_receipts.OciReceiptMissing, match="bundle pull") as failure:
        restore_oci_source(replace(identity, pinned_ref=absent_pin))
    assert absent_pin in str(failure.value)
    assert calls == [TAG]
