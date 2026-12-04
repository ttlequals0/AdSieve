"""Write docs/api-reference.md and docs/admin-api-reference.md from the contract documents.

python3 scripts/generate_api_reference.py [--check]
"""

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "contract"
DOCS = ROOT / "docs"

# (source document, target page, page title, version label)
PAGES = (
    ("openapi.json", "api-reference.md", "API reference", "Contract version"),
    (
        "admin-openapi.json",
        "admin-api-reference.md",
        "Admin API reference",
        "Admin contract version",
    ),
)
METHODS = ("get", "post", "put", "patch", "delete")
CONSTRAINTS = (
    ("minimum", "minimum"),
    ("maximum", "maximum"),
    ("exclusiveMinimum", "exclusive minimum"),
    ("exclusiveMaximum", "exclusive maximum"),
    ("minLength", "minimum length"),
    ("maxLength", "maximum length"),
    ("minItems", "minimum items"),
    ("maxItems", "maximum items"),
    ("pattern", "pattern"),
    ("format", "format"),
)


def slug(heading: str) -> str:
    """The anchor GitHub gives a heading."""
    return re.sub(r"[^a-z0-9_ -]", "", heading.lower()).replace(" ", "-")


def cell(text: Any) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def code(text: Any) -> str:
    return "`" + str(text).replace("`", "'") + "`"


def ref_link(ref: str) -> str:
    name = ref.rsplit("/", 1)[1]
    return f"[{name}](#{slug(name)})"


def type_of(schema: dict[str, Any]) -> str:
    """A one-line type for a schema, with links to named schemas."""
    if "$ref" in schema:
        return ref_link(schema["$ref"])
    for key in ("anyOf", "oneOf"):
        if key in schema:
            parts = [type_of(s) for s in schema[key] if s.get("type") != "null"]
            if len(parts) < len(schema[key]):
                parts.append("null")
            return " or ".join(parts)
    if "allOf" in schema:
        return " and ".join(type_of(s) for s in schema["allOf"])
    if "const" in schema:
        return code(json.dumps(schema["const"]))
    if "enum" in schema:
        return "one of " + ", ".join(code(v) for v in schema["enum"])
    kind = schema.get("type", "any")
    if isinstance(kind, list):
        return " or ".join(kind)
    if kind == "array":
        return "array of " + type_of(schema.get("items", {}))
    if kind == "object" and isinstance(schema.get("additionalProperties"), dict):
        return "map of string to " + type_of(schema["additionalProperties"])
    return str(kind)


def whole(value: Any) -> Any:
    """1.0 as 1, so a limit reads as the integer it is."""
    return int(value) if isinstance(value, float) and value.is_integer() else value


def notes_of(schema: dict[str, Any]) -> str:
    """Description, limits and default of a schema or parameter, as one cell."""
    parts = [cell(schema["description"]).rstrip(".")] if schema.get("description") else []
    for source in (schema, *schema.get("anyOf", [])):
        for key, label in CONSTRAINTS:
            if key in source:
                parts.append(f"{label} {code(whole(source[key]))}")
    if "default" in schema:
        parts.append("default " + code(json.dumps(schema["default"])))
    return cell(". ".join(parts))


def parameters_table(params: list[dict[str, Any]]) -> list[str]:
    lines = ["| Name | In | Type | Required | Description |", "|---|---|---|---|---|"]
    for p in sorted(params, key=lambda p: (p["in"], p["name"])):
        schema = p.get("schema", {})
        notes = notes_of(
            {**schema, **({"description": p["description"]} if "description" in p else {})}
        )
        lines.append(
            f"| {code(p['name'])} | {p['in']} | {cell(type_of(schema))} | "
            f"{'yes' if p.get('required') else 'no'} | {notes} |"
        )
    return lines


def content_type(content: dict[str, Any]) -> str:
    media, body = next(iter(sorted(content.items())))
    return f"{code(media)}, {type_of(body.get('schema', {}))}"


def route_section(path: str, method: str, op: dict[str, Any]) -> list[str]:
    lines = [f"### {method.upper()} {path}", ""]
    lines.append(f"{op.get('summary', '')} (operation {code(op['operationId'])}).")
    if op.get("description"):
        lines += ["", op["description"]]
    if op.get("parameters"):
        lines += ["", "**Parameters**", "", *parameters_table(op["parameters"])]
    if "requestBody" in op:
        body = op["requestBody"]
        required = "required" if body.get("required") else "optional"
        lines += ["", f"**Request body** ({required}): {content_type(body['content'])}"]
    lines += ["", "**Responses**", "", "| Status | Description | Body |", "|---|---|---|"]
    for status, response in sorted(op["responses"].items()):
        body_type = content_type(response["content"]) if response.get("content") else "none"
        headers = ", ".join(code(h) for h in sorted(response.get("headers", {})))
        description = cell(response.get("description", ""))
        if headers:
            description += f" Header: {headers}."
        lines.append(f"| {status} | {description} | {cell(body_type)} |")
    return lines + [""]


def schema_section(name: str, schema: dict[str, Any]) -> list[str]:
    lines = [f"### {name}", ""]
    if schema.get("description"):
        lines += [schema["description"], ""]
    if "properties" in schema:
        required = set(schema.get("required", []))
        lines += ["| Field | Type | Required | Description |", "|---|---|---|---|"]
        for field, sub in schema["properties"].items():
            lines.append(
                f"| {code(field)} | {cell(type_of(sub))} | {'yes' if field in required else 'no'} "
                f"| {notes_of(sub)} |"
            )
        if schema.get("additionalProperties") is False:
            lines += ["", "Unknown fields are refused."]
    else:
        extra = notes_of({**schema, "description": ""})
        lines.append(f"Type: {type_of(schema)}." + (f" {extra}." if extra else ""))
    return lines + [""]


def render_page(source: str, title: str, label: str) -> str:
    doc = json.loads((CONTRACT / source).read_text(encoding="ascii"))
    routes = [
        (path, method, item[method])
        for path, item in sorted(doc["paths"].items())
        for method in METHODS
        if method in item
    ]
    lines = [
        f"# {title}",
        "",
        f"{label}: {code(doc['info']['version'])}. {doc['info'].get('description', '').rstrip('.')}.",
        "",
        f"Generated from [contract/{source}](../contract/{source}) by "
        "`scripts/generate_api_reference.py`. Do not edit by hand.",
        "",
        "## Routes",
        "",
        "| Route | Summary |",
        "|---|---|",
    ]
    for path, method, op in routes:
        anchor = slug(f"{method.upper()} {path}")
        lines.append(f"| [{method.upper()} {path}](#{anchor}) | {cell(op.get('summary', ''))} |")
    lines += ["", "## Operations", ""]
    for path, method, op in routes:
        lines += route_section(path, method, op)
    lines += ["## Schemas", ""]
    for name, schema in sorted(doc["components"]["schemas"].items()):
        lines += schema_section(name, schema)
    lines += ["[Back to the README](../README.md)", ""]
    return "\n".join(lines)


def main() -> int:
    outputs = [
        (DOCS / target, render_page(source, title, label)) for source, target, title, label in PAGES
    ]
    for _, text in outputs:
        text.encode("ascii")
    if "--check" in sys.argv:
        stale = [
            t for t, text in outputs if not t.exists() or t.read_text(encoding="ascii") != text
        ]
        for target in stale:
            print(f"docs/{target.name} is out of date; run scripts/generate_api_reference.py")
        return 1 if stale else 0
    for target, text in outputs:
        target.write_text(text, encoding="ascii")
    return 0


if __name__ == "__main__":
    sys.exit(main())
