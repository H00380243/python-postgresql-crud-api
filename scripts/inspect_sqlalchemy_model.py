#!/usr/bin/env python3
"""Inspect SQLAlchemy-style model source and emit CRUD-relevant metadata as JSON.

This parser intentionally avoids importing the project. It uses AST heuristics for
common SQLAlchemy 1.x/2.x and SQLModel declarations, so treat output as a starting
summary and verify against the source before generating code.
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path
from typing import Any


COLUMN_CALLS = {"Column", "mapped_column", "Field"}
RELATIONSHIP_CALLS = {"relationship", "Relationship"}
SERVER_MANAGED_NAMES = {
    "id",
    "created_at",
    "updated_at",
    "deleted_at",
    "created_by",
    "updated_by",
}


def dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = dotted_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    if isinstance(node, ast.Subscript):
        return dotted_name(node.value)
    if isinstance(node, ast.Call):
        return dotted_name(node.func)
    if isinstance(node, ast.Constant):
        return repr(node.value)
    return ""


def literal_value(node: ast.AST) -> Any:
    try:
        return ast.literal_eval(node)
    except Exception:
        name = dotted_name(node)
        return name or ast.unparse(node) if hasattr(ast, "unparse") else None


def call_name(node: ast.AST) -> str:
    return dotted_name(node.func) if isinstance(node, ast.Call) else ""


def is_call(node: ast.AST, names: set[str]) -> bool:
    name = call_name(node).split(".")[-1]
    return name in names


def annotation_name(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    text = ast.unparse(node) if hasattr(ast, "unparse") else dotted_name(node)
    return text or None


def keyword_map(call: ast.Call) -> dict[str, Any]:
    return {kw.arg: literal_value(kw.value) for kw in call.keywords if kw.arg}


def positional_type(call: ast.Call) -> str | None:
    if not call.args:
        return None
    first = call.args[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return None
    return dotted_name(first) or (ast.unparse(first) if hasattr(ast, "unparse") else None)


def find_column_call(value: ast.AST | None) -> ast.Call | None:
    if value is None:
        return None
    if isinstance(value, ast.Call) and is_call(value, COLUMN_CALLS | RELATIONSHIP_CALLS):
        return value
    # SQLAlchemy 2.x often uses cast/Annotated wrappers less commonly; inspect nested calls shallowly.
    for child in ast.iter_child_nodes(value):
        if isinstance(child, ast.Call) and is_call(child, COLUMN_CALLS | RELATIONSHIP_CALLS):
            return child
    return None


def table_name_from_class(cls: ast.ClassDef) -> str | None:
    for stmt in cls.body:
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name) and target.id == "__tablename__":
                    value = literal_value(stmt.value)
                    return value if isinstance(value, str) else None
    return None


def class_looks_like_model(cls: ast.ClassDef) -> bool:
    base_names = {dotted_name(base).split(".")[-1] for base in cls.bases}
    if base_names & {"Base", "SQLModel", "DeclarativeBase", "Model"}:
        return True
    if table_name_from_class(cls):
        return True
    for stmt in cls.body:
        value = None
        if isinstance(stmt, ast.AnnAssign):
            value = stmt.value
        elif isinstance(stmt, ast.Assign):
            value = stmt.value
        if find_column_call(value):
            return True
    return False


def extract_field(target_name: str, annotation: str | None, call: ast.Call | None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "name": target_name,
        "annotation": annotation,
        "kind": "attribute",
        "type": annotation,
        "primary_key": False,
        "nullable": None,
        "unique": False,
        "indexed": False,
        "default": None,
        "server_default": None,
        "foreign_key": None,
        "client_writable": target_name not in SERVER_MANAGED_NAMES,
    }
    if call is None:
        return data

    short_call = call_name(call).split(".")[-1]
    data["kind"] = "relationship" if short_call in RELATIONSHIP_CALLS else "column"
    kwargs = keyword_map(call)
    data["call"] = short_call
    data["type"] = annotation or positional_type(call)
    data["primary_key"] = bool(kwargs.get("primary_key", False))
    data["nullable"] = kwargs.get("nullable")
    data["unique"] = bool(kwargs.get("unique", False))
    data["indexed"] = bool(kwargs.get("index", kwargs.get("indexed", False)))
    data["default"] = kwargs.get("default")
    data["server_default"] = kwargs.get("server_default")

    for arg in call.args:
        if isinstance(arg, ast.Call) and call_name(arg).split(".")[-1] == "ForeignKey" and arg.args:
            data["foreign_key"] = literal_value(arg.args[0])
        elif isinstance(arg, ast.Constant) and isinstance(arg.value, str) and "." in arg.value:
            data["foreign_key"] = arg.value

    if data["primary_key"] or data["default"] is not None or data["server_default"] is not None:
        data["client_writable"] = False
    if target_name.endswith("_at") and target_name in SERVER_MANAGED_NAMES:
        data["client_writable"] = False
    return data


def target_names(target: ast.AST) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, ast.Tuple):
        return [elt.id for elt in target.elts if isinstance(elt, ast.Name)]
    return []


def inspect_model_file(path: Path, only_class: str | None = None) -> dict[str, Any]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    models = []
    for cls in [node for node in tree.body if isinstance(node, ast.ClassDef)]:
        if only_class and cls.name != only_class:
            continue
        if not class_looks_like_model(cls):
            continue

        fields = []
        for stmt in cls.body:
            if isinstance(stmt, ast.AnnAssign):
                names = target_names(stmt.target)
                call = find_column_call(stmt.value)
                for name in names:
                    if name.startswith("_"):
                        continue
                    fields.append(extract_field(name, annotation_name(stmt.annotation), call))
            elif isinstance(stmt, ast.Assign):
                call = find_column_call(stmt.value)
                if call is None:
                    continue
                for target in stmt.targets:
                    for name in target_names(target):
                        if not name.startswith("_"):
                            fields.append(extract_field(name, None, call))

        models.append(
            {
                "class_name": cls.name,
                "table_name": table_name_from_class(cls),
                "fields": fields,
                "primary_keys": [f["name"] for f in fields if f.get("primary_key")],
                "client_writable_fields": [f["name"] for f in fields if f.get("kind") == "column" and f.get("client_writable")],
                "relationships": [f["name"] for f in fields if f.get("kind") == "relationship"],
            }
        )

    return {"source": str(path), "models": models}


def main() -> int:
    if len(sys.argv) not in {2, 3}:
        print("Usage: inspect_sqlalchemy_model.py <model-file.py> [ClassName]", file=sys.stderr)
        return 2
    path = Path(sys.argv[1]).expanduser().resolve()
    if not path.exists():
        print(f"File not found: {path}", file=sys.stderr)
        return 2
    result = inspect_model_file(path, sys.argv[2] if len(sys.argv) == 3 else None)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
