from __future__ import annotations

from collections.abc import Mapping
import heapq
from typing import Any
from uuid import UUID


class PortabilityReferences:
    """Collect only identifiers, leaving the portable documents on disk."""

    def __init__(self) -> None:
        self.imported: set[tuple[str, str]] = set()
        self.references: set[tuple[str, str]] = set()
        self.components: dict[str, set[str]] = {}

    def observe(self, name: str, entity: Any) -> None:
        entity_id = str(entity.uuid)
        self.imported.add((name, entity_id))
        if name == "ingredient":
            self._add("ingredient_group", entity.group_uuid)
            self._add("ingredient_rayon", entity.rayon_uuid)
            for substitute in entity.substitution_profile.substitute_ingredient_uuids:
                self._add("ingredient", substitute)
        elif name == "recipe":
            for line in entity.ingredients:
                self._add("ingredient", line.ingredient_uuid)
            for line in entity.equipment:
                self._add("equipment", line.equipment_uuid)
            for tag in entity.tag_uuids:
                self._add("tag", tag)
            children = {str(component.recipe_uuid) for component in entity.components}
            self.components[entity_id] = children
            self.references.update(("recipe", child) for child in children)

    def _add(self, name: str, value: Any) -> None:
        if value is not None:
            self.references.add((name, str(value)))

    async def missing(
        self, bindings: Mapping[str, Any], *, include_imported: bool = False,
    ) -> list[tuple[str, str]]:
        unresolved = self.references if include_imported else self.references - self.imported
        missing: list[tuple[str, str]] = []
        for name, entity_id in sorted(unresolved):
            binding = bindings.get(name)
            if binding is None or await binding.service.read(UUID(entity_id)) is None:
                missing.append((name, entity_id))
        return missing

    def recipe_order(self) -> list[str] | None:
        imported = set(self.components)
        dependencies = {key: children & imported for key, children in self.components.items()}
        parents = _parents(dependencies)
        ready = [key for key, children in dependencies.items() if not children]
        heapq.heapify(ready)
        ordered: list[str] = []
        while ready:
            child = heapq.heappop(ready)
            ordered.append(child)
            _release_parents(child, parents, dependencies, ready)
        return ordered if len(ordered) == len(imported) else None


def _parents(dependencies: dict[str, set[str]]) -> dict[str, set[str]]:
    parents: dict[str, set[str]] = {key: set() for key in dependencies}
    for parent, children in dependencies.items():
        for child in children:
            parents[child].add(parent)
    return parents


def _release_parents(
    child: str, parents: dict[str, set[str]], dependencies: dict[str, set[str]], ready: list[str],
) -> None:
    for parent in parents[child]:
        dependencies[parent].remove(child)
        if not dependencies[parent]:
            heapq.heappush(ready, parent)
