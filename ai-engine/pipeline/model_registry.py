"""Versioned local model registry with SHA-256 integrity and offline CLI (D50/D51).

The engine only reads artifacts listed as the active model for each kind. Training and
registration are offline tools; runtime inference never writes the registry. Every
approval and rollback appends a history entry, and every verification checks the file
SHA-256 against the recorded value.

CLI (from `ai-engine/`):

    python -m pipeline.model_registry list
    python -m pipeline.model_registry verify
    python -m pipeline.model_registry register --kind digit --file models/x.npz --version v2
    python -m pipeline.model_registry approve digit_mlp_v2
    python -m pipeline.model_registry rollback --kind digit
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
DEFAULT_REGISTRY_PATH = MODELS_DIR / "registry.json"
SCHEMA_VERSION = 1
MODEL_KINDS = ("digit", "checkbox", "handwriting")
MODEL_STATUSES = ("active", "candidate", "shadow", "archived")
_NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_]*$")


class RegistryError(ValueError):
    """The registry or a model artifact is missing, invalid or tampered with."""


def registry_path(path: str | Path | None = None) -> Path:
    if path is not None:
        return Path(path)
    override = os.environ.get("OPENFLOW_MODEL_REGISTRY")
    return Path(override) if override else DEFAULT_REGISTRY_PATH


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _validate_registry(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise RegistryError("registry root must be a JSON object")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise RegistryError("unsupported registry schema_version")
    models = data.get("models")
    active = data.get("active")
    history = data.get("history", [])
    if not isinstance(models, dict):
        raise RegistryError("registry models must be an object")
    if not isinstance(active, dict):
        raise RegistryError("registry active map must be an object")
    if not isinstance(history, list):
        raise RegistryError("registry history must be a list")
    for name, entry in models.items():
        if not isinstance(name, str) or not _NAME_PATTERN.match(name):
            raise RegistryError(f"invalid model name: {name!r}")
        if not isinstance(entry, dict):
            raise RegistryError(f"model '{name}' must be an object")
        if entry.get("kind") not in MODEL_KINDS:
            raise RegistryError(f"model '{name}' has invalid kind")
        if entry.get("status") not in MODEL_STATUSES:
            raise RegistryError(f"model '{name}' has invalid status")
        if not isinstance(entry.get("file"), str) or not entry["file"].strip():
            raise RegistryError(f"model '{name}' has no file")
        if not isinstance(entry.get("sha256"), str) or len(entry["sha256"]) != 64:
            raise RegistryError(f"model '{name}' has invalid sha256")
        if "vocabulary_file" in entry:
            if not isinstance(entry["vocabulary_file"], str) or not entry[
                "vocabulary_file"
            ].strip():
                raise RegistryError(f"model '{name}' has invalid vocabulary_file")
            if "vocabulary_sha256" in entry and (
                not isinstance(entry["vocabulary_sha256"], str)
                or len(entry["vocabulary_sha256"]) != 64
            ):
                raise RegistryError(f"model '{name}' has invalid vocabulary_sha256")
    for kind, name in active.items():
        if kind not in MODEL_KINDS:
            raise RegistryError(f"active map has invalid kind '{kind}'")
        if name not in models:
            raise RegistryError(f"active model '{name}' for '{kind}' is not registered")
        entry = models[name]
        if entry["kind"] != kind:
            raise RegistryError(f"active model '{name}' has wrong kind for '{kind}'")
        if entry["status"] != "active":
            raise RegistryError(f"active model '{name}' is not marked active")
    return data


def load_registry(path: str | Path | None = None) -> dict[str, Any]:
    source = registry_path(path)
    if not source.is_file():
        raise RegistryError(f"model registry not found: {source}")
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RegistryError(f"cannot read model registry {source}: {exc}") from exc
    return _validate_registry(data)


def save_registry(data: dict[str, Any], path: str | Path | None = None) -> None:
    _validate_registry(data)
    target = registry_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    # Always write LF so hashes match Linux checkouts (Render/Docker/CI).
    target.write_bytes(text.encode("utf-8"))


def _relative_path(value: str, base: Path, what: str) -> Path:
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts:
        raise RegistryError(f"{what} must stay inside the model directory")
    return (base / relative).resolve()


def _artifact_path(registry: dict[str, Any], entry: dict[str, Any], base: Path) -> Path:
    del registry
    return _relative_path(entry["file"], base, "model file")


def verify_registry(path: str | Path | None = None) -> list[str]:
    """Return a list of integrity errors; an empty list means the registry is usable."""
    source = registry_path(path)
    try:
        registry = load_registry(source)
    except RegistryError as exc:
        return [str(exc)]
    base = source.parent
    errors: list[str] = []
    for kind in MODEL_KINDS:
        if kind not in registry["active"]:
            errors.append(f"no active model for kind '{kind}'")
    for name, entry in registry["models"].items():
        try:
            artifact = _artifact_path(registry, entry, base)
        except RegistryError as exc:
            errors.append(f"{name}: {exc}")
            continue
        if not artifact.is_file():
            errors.append(f"{name}: missing file {entry['file']}")
            continue
        digest = sha256_file(artifact)
        if digest != entry["sha256"]:
            errors.append(f"{name}: sha256 mismatch")
        if entry.get("vocabulary_file"):
            try:
                vocabulary = _relative_path(
                    entry["vocabulary_file"], base, "vocabulary file"
                )
            except RegistryError as exc:
                errors.append(f"{name}: {exc}")
                continue
            if not vocabulary.is_file():
                errors.append(f"{name}: missing vocabulary file {entry['vocabulary_file']}")
            elif entry.get("vocabulary_sha256") and (
                sha256_file(vocabulary) != entry["vocabulary_sha256"]
            ):
                errors.append(f"{name}: vocabulary sha256 mismatch")
    return errors


def verify_or_raise(path: str | Path | None = None) -> dict[str, Any]:
    errors = verify_registry(path)
    if errors:
        raise RegistryError("model registry verification failed: " + "; ".join(errors))
    return load_registry(path)


def active_model_name(kind: str, path: str | Path | None = None) -> str:
    if kind not in MODEL_KINDS:
        raise RegistryError(f"unknown model kind '{kind}'")
    registry = load_registry(path)
    name = registry["active"].get(kind)
    if not name:
        raise RegistryError(f"no active model for kind '{kind}'")
    return str(name)


def resolve_active_model(
    kind: str, path: str | Path | None = None
) -> tuple[Path, dict[str, Any]]:
    """Resolve and integrity-check the active artifact (and optional vocabulary)."""
    if kind not in MODEL_KINDS:
        raise RegistryError(f"unknown model kind '{kind}'")
    source = registry_path(path)
    registry = load_registry(source)
    name = registry["active"].get(kind)
    if not name:
        raise RegistryError(f"no active model for kind '{kind}'")
    entry = dict(registry["models"][name])
    artifact = _artifact_path(registry, entry, source.parent)
    if not artifact.is_file():
        raise RegistryError(f"active model file not found: {artifact}")
    if sha256_file(artifact) != entry["sha256"]:
        raise RegistryError(f"active model '{name}' failed sha256 verification")
    if entry.get("vocabulary_file"):
        vocabulary = _relative_path(
            entry["vocabulary_file"], source.parent, "vocabulary file"
        )
        if not vocabulary.is_file():
            raise RegistryError(f"active model vocabulary not found: {vocabulary}")
        if entry.get("vocabulary_sha256") and (
            sha256_file(vocabulary) != entry["vocabulary_sha256"]
        ):
            raise RegistryError(f"active model '{name}' failed vocabulary verification")
        entry["vocabulary_path"] = str(vocabulary)
    return artifact, entry


def resolve_active_path(kind: str, path: str | Path | None = None) -> Path:
    """Resolve and integrity-check the active artifact for `kind`."""
    return resolve_active_model(kind, path)[0]


def register_model(
    kind: str,
    artifact: str | Path,
    *,
    name: str | None = None,
    version: str | None = None,
    notes: str = "",
    metrics: dict[str, Any] | None = None,
    status: str = "candidate",
    path: str | Path | None = None,
    vocabulary: str | Path | None = None,
) -> str:
    """Copy one artifact into the model directory and register it as a candidate."""
    if kind not in MODEL_KINDS:
        raise RegistryError(f"unknown model kind '{kind}'")
    if status not in {"candidate", "shadow"}:
        raise RegistryError("register_model accepts candidate or shadow status")
    registry_file = registry_path(path)
    registry = load_registry(registry_file)
    source = Path(artifact)
    if not source.is_file():
        raise RegistryError(f"model artifact not found: {source}")
    model_name = (name or source.stem).lower()
    if not _NAME_PATTERN.match(model_name):
        raise RegistryError("model name must be lowercase letters, digits or underscores")
    if model_name in registry["models"]:
        raise RegistryError(f"model '{model_name}' is already registered")
    target_dir = registry_file.parent
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        relative = source.resolve().relative_to(target_dir.resolve())
        destination = source.resolve()
    except ValueError:
        destination = target_dir / source.name
        if destination.exists():
            raise RegistryError(
                f"cannot copy {source.name}: destination already exists"
            ) from None
        shutil.copy2(source, destination)
        relative = Path(source.name)
    entry: dict[str, Any] = {
        "kind": kind,
        "file": relative.as_posix(),
        "version": version or source.stem,
        "sha256": sha256_file(destination),
        "status": status,
        "registered_at": _timestamp(),
        "metrics": metrics or {},
        "notes": notes,
    }
    if vocabulary is not None:
        vocab_source = Path(vocabulary)
        if not vocab_source.is_file():
            raise RegistryError(f"vocabulary file not found: {vocab_source}")
        try:
            vocab_relative = vocab_source.resolve().relative_to(target_dir.resolve())
            vocab_destination = vocab_source.resolve()
        except ValueError:
            vocab_destination = target_dir / vocab_source.name
            if vocab_destination.exists():
                raise RegistryError(
                    f"cannot copy vocabulary {vocab_source.name}: destination exists"
                ) from None
            shutil.copy2(vocab_source, vocab_destination)
            vocab_relative = Path(vocab_source.name)
        entry["vocabulary_file"] = vocab_relative.as_posix()
        entry["vocabulary_sha256"] = sha256_file(vocab_destination)
    registry["models"][model_name] = entry
    save_registry(registry, registry_file)
    return model_name


def approve_model(name: str, path: str | Path | None = None) -> dict[str, Any]:
    registry_file = registry_path(path)
    registry = load_registry(registry_file)
    entry = registry["models"].get(name)
    if entry is None:
        raise RegistryError(f"model '{name}' is not registered")
    artifact = _artifact_path(registry, entry, registry_file.parent)
    if not artifact.is_file():
        raise RegistryError(f"model artifact not found: {artifact}")
    if sha256_file(artifact) != entry["sha256"]:
        raise RegistryError(f"model '{name}' failed sha256 verification")
    if entry.get("vocabulary_file"):
        vocabulary = _relative_path(
            entry["vocabulary_file"], registry_file.parent, "vocabulary file"
        )
        if not vocabulary.is_file():
            raise RegistryError(f"model '{name}' vocabulary file not found")
        if entry.get("vocabulary_sha256") and (
            sha256_file(vocabulary) != entry["vocabulary_sha256"]
        ):
            raise RegistryError(f"model '{name}' failed vocabulary verification")
    kind = entry["kind"]
    previous = registry["active"].get(kind)
    if previous == name:
        return registry
    if previous:
        registry["models"][previous]["status"] = "archived"
    entry["status"] = "active"
    registry["active"][kind] = name
    registry.setdefault("history", []).append(
        {
            "action": "approve",
            "kind": kind,
            "name": name,
            "previous_active": previous,
            "at": _timestamp(),
        }
    )
    save_registry(registry, registry_file)
    return registry


def rollback_model(kind: str, path: str | Path | None = None) -> str:
    """Restore the previous active model for `kind` from the approval history."""
    if kind not in MODEL_KINDS:
        raise RegistryError(f"unknown model kind '{kind}'")
    registry_file = registry_path(path)
    registry = load_registry(registry_file)
    current = registry["active"].get(kind)
    previous: str | None = None
    for event in reversed(registry.get("history", [])):
        if event.get("kind") != kind:
            continue
        candidate = event.get("previous_active")
        if candidate and candidate != current and candidate in registry["models"]:
            previous = candidate
            break
    if previous is None:
        raise RegistryError(f"no previous active model to roll back for '{kind}'")
    entry = registry["models"][previous]
    artifact = _artifact_path(registry, entry, registry_file.parent)
    if not artifact.is_file() or sha256_file(artifact) != entry["sha256"]:
        raise RegistryError(f"rollback model '{previous}' failed verification")
    if entry.get("vocabulary_file"):
        vocabulary = _relative_path(
            entry["vocabulary_file"], registry_file.parent, "vocabulary file"
        )
        if not vocabulary.is_file():
            raise RegistryError(f"rollback model '{previous}' vocabulary file not found")
        if entry.get("vocabulary_sha256") and (
            sha256_file(vocabulary) != entry["vocabulary_sha256"]
        ):
            raise RegistryError(f"rollback model '{previous}' failed vocabulary verification")
    if current and current in registry["models"]:
        registry["models"][current]["status"] = "archived"
    entry["status"] = "active"
    registry["active"][kind] = previous
    registry.setdefault("history", []).append(
        {
            "action": "rollback",
            "kind": kind,
            "name": previous,
            "previous_active": current,
            "at": _timestamp(),
        }
    )
    save_registry(registry, registry_file)
    return previous


def _print_list(registry: dict[str, Any]) -> None:
    active = registry["active"]
    for name in sorted(registry["models"]):
        entry = registry["models"][name]
        marker = "*" if active.get(entry["kind"]) == name else " "
        print(
            f"{marker} {name}  kind={entry['kind']}  status={entry['status']}  "
            f"version={entry.get('version', '')}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=None)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="list registered models")
    sub.add_parser("verify", help="verify artifact hashes and active models")
    register = sub.add_parser("register", help="register a candidate artifact")
    register.add_argument("--kind", required=True, choices=MODEL_KINDS)
    register.add_argument("--file", required=True, type=Path)
    register.add_argument("--name", default=None)
    register.add_argument("--version", default=None)
    register.add_argument("--notes", default="")
    register.add_argument(
        "--vocabulary",
        type=Path,
        default=None,
        help="vocabulary JSON sidecar (ONNX models)",
    )
    approve = sub.add_parser("approve", help="activate a registered model")
    approve.add_argument("name")
    rollback = sub.add_parser("rollback", help="restore the previous active model")
    rollback.add_argument("--kind", required=True, choices=MODEL_KINDS)
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            _print_list(load_registry(args.registry))
        elif args.command == "verify":
            errors = verify_registry(args.registry)
            if errors:
                for error in errors:
                    print(f"error: {error}", file=sys.stderr)
                return 1
            print("registry verified")
        elif args.command == "register":
            name = register_model(
                args.kind,
                args.file,
                name=args.name,
                version=args.version,
                notes=args.notes,
                path=args.registry,
                vocabulary=args.vocabulary,
            )
            print(name)
        elif args.command == "approve":
            approve_model(args.name, args.registry)
            print(f"active: {args.name}")
        elif args.command == "rollback":
            previous = rollback_model(args.kind, args.registry)
            print(f"active: {previous}")
    except RegistryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
