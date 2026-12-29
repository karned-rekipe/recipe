from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path
import sqlite3
import tempfile
from typing import Any
from uuid import UUID


class PortabilityReferences:
    """Keep import identifiers and the recipe dependency graph in a private index."""

    def __enter__(self) -> PortabilityReferences:
        self._directory = tempfile.TemporaryDirectory(prefix="recipe-portability-index-")
        connection: sqlite3.Connection | None = None
        try:
            connection = sqlite3.connect(Path(self._directory.name) / "references.sqlite")
            connection.execute("PRAGMA journal_mode=OFF")
            connection.execute("PRAGMA temp_store=FILE")
            connection.executescript("""
                CREATE TABLE objects (
                    seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, identifier TEXT NOT NULL,
                    position INTEGER NOT NULL, UNIQUE(kind, identifier)
                );
                CREATE TABLE refs (kind TEXT NOT NULL, identifier TEXT NOT NULL,
                                   PRIMARY KEY(kind, identifier));
                CREATE TABLE edges (parent TEXT NOT NULL, child TEXT NOT NULL,
                                    PRIMARY KEY(parent, child));
                CREATE INDEX edges_by_child ON edges(child, parent);
                CREATE TABLE remaining (identifier TEXT PRIMARY KEY, dependencies INTEGER NOT NULL);
                CREATE INDEX remaining_ready ON remaining(dependencies, identifier);
                CREATE TABLE recipe_order (seq INTEGER PRIMARY KEY, identifier TEXT UNIQUE NOT NULL);
            """)
        except BaseException:
            if connection is not None:
                connection.close()
            self._directory.cleanup()
            raise
        assert connection is not None
        self._connection = connection
        self._ordered: bool | None = None
        return self

    def __exit__(self, *_: object) -> None:
        try:
            self._connection.close()
        finally:
            self._directory.cleanup()

    def observe(self, name: str, entity: Any, position: int = 0) -> bool:
        entity_id = str(entity.uuid)
        cursor = self._connection.execute(
            "INSERT OR IGNORE INTO objects(kind,identifier,position) VALUES (?,?,?)",
            (name, entity_id, position),
        )
        if cursor.rowcount != 1:
            return False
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
            for component in entity.components:
                child = str(component.recipe_uuid)
                self._add("recipe", child)
                self._connection.execute(
                    "INSERT OR IGNORE INTO edges VALUES (?,?)", (entity_id, child),
                )
        return True

    def _add(self, name: str, value: Any) -> None:
        if value is not None:
            self._connection.execute(
                "INSERT OR IGNORE INTO refs VALUES (?,?)", (name, str(value)),
            )

    async def missing(
        self, bindings: Mapping[str, Any], *, include_imported: bool = False,
    ) -> list[tuple[str, str]]:
        query = "SELECT kind,identifier FROM refs"
        if not include_imported:
            query += (" WHERE NOT EXISTS (SELECT 1 FROM objects WHERE objects.kind=refs.kind "
                      "AND objects.identifier=refs.identifier)")
        query += " ORDER BY kind,identifier"
        missing: list[tuple[str, str]] = []
        for name, entity_id in self._connection.execute(query):
            binding = bindings.get(name)
            if binding is None or await binding.service.read(UUID(entity_id)) is None:
                missing.append((name, entity_id))
                if len(missing) == 10:
                    break
        return missing

    def prepare_recipe_order(self) -> bool:
        if self._ordered is not None:
            return self._ordered
        self._connection.execute("""
            INSERT INTO remaining(identifier,dependencies)
            SELECT o.identifier, COUNT(child.identifier)
            FROM objects AS o
            LEFT JOIN edges AS e ON e.parent=o.identifier
            LEFT JOIN objects AS child ON child.kind='recipe' AND child.identifier=e.child
            WHERE o.kind='recipe' GROUP BY o.identifier
        """)
        while True:
            row = self._connection.execute(
                "SELECT identifier FROM remaining WHERE dependencies=0 ORDER BY identifier LIMIT 1"
            ).fetchone()
            if row is None:
                break
            identifier = row[0]
            self._connection.execute("DELETE FROM remaining WHERE identifier=?", (identifier,))
            self._connection.execute("INSERT INTO recipe_order(identifier) VALUES (?)", (identifier,))
            self._connection.execute(
                "UPDATE remaining SET dependencies=dependencies-1 WHERE identifier IN "
                "(SELECT parent FROM edges WHERE child=?)", (identifier,),
            )
        self._ordered = self._connection.execute("SELECT 1 FROM remaining LIMIT 1").fetchone() is None
        return self._ordered

    def positions(self, name: str, *, recipe_order: bool = False) -> Iterator[int]:
        if recipe_order:
            query = ("SELECT objects.position FROM recipe_order JOIN objects "
                     "ON objects.kind='recipe' AND objects.identifier=recipe_order.identifier "
                     "ORDER BY recipe_order.seq")
            rows = self._connection.execute(query)
        else:
            rows = self._connection.execute(
                "SELECT position FROM objects WHERE kind=? ORDER BY seq", (name,),
            )
        for row in rows:
            yield int(row[0])
