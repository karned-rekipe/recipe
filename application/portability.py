from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import tempfile
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from application.portability_references import PortabilityReferences


MAX_COLLISION_SAMPLES = 100


def _append_collision(collisions: list[dict[str, str]], kind: str, identifier: str) -> None:
    if len(collisions) < MAX_COLLISION_SAMPLES:
        collisions.append({"type": kind, "uuid": identifier})


def _collision_report(collisions: list[dict[str, str]], count: int) -> dict[str, Any]:
    truncated = count > len(collisions)
    return {
        "collisions": collisions,
        "collision_count": count,
        "collisions_truncated": truncated,
        "warnings": ["La liste des conflits est limitée aux 100 premiers éléments."] if truncated else [],
    }


class EntityService(Protocol):
    async def find_all(self) -> list[Any]: ...

    async def read(self, uuid: Any) -> Any | None: ...

    async def create(self, entity: Any) -> Any: ...

    async def update(self, entity: Any) -> Any: ...


@dataclass(frozen=True, slots=True)
class EntityBinding:
    name: str
    model: type[BaseModel]
    service: EntityService
    stream: Callable[[], AsyncIterator[Any]] | None = None
    count: Callable[[], Awaitable[int]] | None = None


class PortabilityValidationError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class RecipePortabilityService:
    schema_version = "1.0"

    def __init__(self, bindings: tuple[EntityBinding, ...]) -> None:
        self.bindings = bindings
        self._by_name = {binding.name: binding for binding in bindings}

    async def export_lines(self, expected_count: int | None = None) -> AsyncIterator[bytes]:
        exported = 0
        for binding in self.bindings:
            async for entity in self._entities(binding):
                envelope = {
                    "type": binding.name,
                    "schema_version": self.schema_version,
                    "data": entity.model_dump(
                        mode="json", exclude_computed_fields=True
                    ),
                }
                yield json.dumps(
                    envelope, ensure_ascii=False, separators=(",", ":")
                ).encode() + b"\n"
                exported += 1
        if expected_count is not None and exported != expected_count:
            raise PortabilityValidationError(
                "export_changed", "Le nombre d'objets a changé pendant l'export"
            )

    async def object_count(self) -> int:
        count = 0
        for binding in self.bindings:
            count += await self._count(binding)
        return count

    @staticmethod
    async def _entities(binding: EntityBinding) -> AsyncIterator[Any]:
        if binding.stream is not None:
            async for entity in binding.stream():
                yield entity
        else:
            for entity in await binding.service.find_all():
                yield entity

    @staticmethod
    async def _count(binding: EntityBinding) -> int:
        if binding.count is not None:
            return await binding.count()
        return len(await binding.service.find_all())

    async def validate(
        self,
        lines: AsyncIterator[bytes],
        *,
        expected_sha256: str,
    ) -> dict[str, Any]:
        digest = hashlib.sha256()
        counts = {binding.name: 0 for binding in self.bindings}
        planned = {"create": 0, "update": 0, "unchanged": 0}
        identical = {binding.name: 0 for binding in self.bindings}
        target_state = hashlib.sha256()
        collisions: list[dict[str, str]] = []
        with PortabilityReferences() as references:
            async for raw_line in lines:
                digest.update(raw_line)
                binding, entity = self._parse_line(raw_line)
                key = (binding.name, str(entity.uuid))
                if not references.observe(binding.name, entity):
                    raise PortabilityValidationError(
                        "duplicate_uuid",
                        f"UUID dupliqué : {key}",
                    )
                counts[binding.name] += 1
                existing = await binding.service.read(entity.uuid)
                action, state_line = _preview_target(binding.name, key[1], entity, existing)
                target_state.update(state_line)
                planned[action] += 1
                if action == "unchanged":
                    identical[binding.name] += 1
                if action == "update":
                    _append_collision(collisions, binding.name, str(entity.uuid))
            if digest.hexdigest() != expected_sha256:
                raise PortabilityValidationError(
                    "content_checksum_invalid",
                    "Checksum invalide",
                )
            await self._validate_references(references)
        target_counts = {binding.name: await self._count(binding) for binding in self.bindings}
        empty_import_ready = all(
            target_counts[binding.name] == identical[binding.name] for binding in self.bindings
        )
        return {
            "valid": True,
            "writes_performed": False,
            "object_count": sum(counts.values()),
            "counts": counts,
            "target_counts": target_counts,
            "empty_import_ready": empty_import_ready,
            "planned": planned,
            "target_state_sha256": target_state.hexdigest(),
            **_collision_report(collisions, planned["update"]),
        }

    async def apply(
        self,
        lines: AsyncIterator[bytes] | None,
        *,
        expected_sha256: str,
        strategy: str,
        source_path: Path | None = None,
    ) -> dict[str, Any]:
        if strategy not in {"reject", "merge", "replace_empty_tenant"}:
            raise PortabilityValidationError(
                "collision_strategy_invalid",
                "Stratégie invalide",
            )
        if (lines is None) == (source_path is None):
            raise ValueError("Exactly one input source is required")
        result = {"created": 0, "updated": 0, "unchanged": 0}
        with PortabilityReferences() as references:
            with source_path.open("rb") if source_path else tempfile.TemporaryFile() as spool:
                await self._index_source(lines, source_path, spool, expected_sha256, references)
                if strategy == "replace_empty_tenant":
                    await self._require_empty_or_replay(spool, references)
                await self._validate_references(references)
                await self._apply_index(spool, references, strategy, result)
            await self._validate_references(references, include_imported=True)
        return {**result, "verified": True, "idempotent": True}

    async def _require_empty_or_replay(
        self, spool: Any, references: PortabilityReferences,
    ) -> None:
        for binding in self.bindings:
            count = await self._count(binding)
            matched = 0
            if count:
                for position in references.positions(binding.name):
                    spool.seek(position)
                    _, entity = self._parse_line(spool.readline())
                    current = await binding.service.read(entity.uuid)
                    if current is None:
                        continue
                    if not _same_entity(current, entity):
                        raise PortabilityValidationError("tenant_not_empty", "Le tenant cible n'est pas vide")
                    matched += 1
                if matched != count or await self._count(binding) != count:
                    raise PortabilityValidationError("tenant_not_empty", "Le tenant cible n'est pas vide")

    async def _index_source(
        self, lines: AsyncIterator[bytes] | None, source_path: Path | None,
        spool: Any, expected_sha256: str, references: PortabilityReferences,
    ) -> None:
        digest = hashlib.sha256()
        position = 0
        source = _file_lines(spool) if source_path else lines
        assert source is not None
        async for raw_line in source:
            digest.update(raw_line)
            binding, entity = self._parse_line(raw_line)
            if not references.observe(binding.name, entity, position):
                raise PortabilityValidationError("duplicate_uuid", "UUID dupliqué")
            position += len(raw_line)
            if source_path is None:
                spool.write(raw_line)
        if digest.hexdigest() != expected_sha256:
            raise PortabilityValidationError("content_checksum_invalid", "Checksum invalide")

    async def _apply_index(
        self, spool: Any, references: PortabilityReferences,
        strategy: str, result: dict[str, int],
    ) -> None:
        for binding in self.bindings:
            for position in references.positions(binding.name, recipe_order=binding.name == "recipe"):
                spool.seek(position)
                parsed_binding, entity = self._parse_line(spool.readline())
                result[await self._apply_entity(parsed_binding, entity, strategy)] += 1

    async def _validate_references(
        self, references: PortabilityReferences, *, include_imported: bool = False,
    ) -> None:
        if not references.prepare_recipe_order():
            raise PortabilityValidationError("recipe_reference_cycle", "Cycle de sous-recettes")
        missing = await references.missing(self._by_name, include_imported=include_imported)
        if missing:
            detail = ", ".join(f"{name}:{entity_id}" for name, entity_id in missing[:10])
            raise PortabilityValidationError("reference_missing", f"Références absentes : {detail}")

    async def _apply_entity(self, binding: EntityBinding, entity: Any, strategy: str) -> str:
        current = await binding.service.read(entity.uuid)
        if current is None:
            await binding.service.create(entity)
            action = "created"
        elif _same_entity(current, entity):
            return "unchanged"
        elif strategy == "merge":
            imported = entity.model_copy(update={"version": current.version})
            await binding.service.update(imported)
            action = "updated"
        else:
            raise PortabilityValidationError("uuid_collision", f"Collision {binding.name}:{entity.uuid}")
        await self._verify_persisted(binding, entity)
        return action
    @staticmethod
    async def _verify_persisted(binding: EntityBinding, entity: Any) -> None:
        persisted = await binding.service.read(entity.uuid)
        if persisted is None or not _same_entity(persisted, entity):
            raise PortabilityValidationError(
                "persisted_mismatch",
                f"Objet importé non vérifié : {binding.name}:{entity.uuid}",
            )

    def _parse_line(self, raw_line: bytes) -> tuple[EntityBinding, Any]:
        try:
            payload = json.loads(raw_line)
            if not isinstance(payload, Mapping):
                raise TypeError
            if payload.get("schema_version") != self.schema_version:
                raise PortabilityValidationError(
                    "schema_incompatible",
                    "Version incompatible",
                )
            binding = self._by_name[str(payload["type"])]
            entity = binding.model.model_validate(payload["data"])
            return binding, entity
        except PortabilityValidationError:
            raise
        except (
            KeyError,
            TypeError,
            ValueError,
            ValidationError,
            json.JSONDecodeError,
        ) as exc:
            raise PortabilityValidationError(
                "invalid_ndjson",
                "Flux Recipe invalide",
            ) from exc


async def _file_lines(source: Any) -> AsyncIterator[bytes]:
    while line := source.readline():
        yield line


def _preview_target(
    name: str, entity_id: str, entity: BaseModel, existing: BaseModel | None
) -> tuple[str, bytes]:
    version = None if existing is None else getattr(existing, "version", None)
    if existing is not None and (type(version) is not int or version < 1):
        raise PortabilityValidationError(
            "target_version_invalid", "Version de la donnée cible invalide"
        )
    state_line = json.dumps(
        [name, entity_id, version], ensure_ascii=True, separators=(",", ":")
    ).encode() + b"\n"
    if existing is None:
        return "create", state_line
    return ("unchanged" if _same_entity(existing, entity) else "update"), state_line


def _same_entity(left: BaseModel, right: BaseModel) -> bool:
    ignored = {"version", "created_at", "updated_at"}
    left_data = left.model_dump(
        mode="json",
        exclude=ignored,
        exclude_computed_fields=True,
    )
    right_data = right.model_dump(
        mode="json",
        exclude=ignored,
        exclude_computed_fields=True,
    )
    return left_data == right_data
