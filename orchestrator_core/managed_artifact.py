"""Pure formatting contract for tracker-managed Markdown artifacts.

The caller supplies templates and tracker decisions; this module performs no I/O.
"""
from __future__ import annotations

import json
import re
import unicodedata
from typing import Any


_TYPES = {"User Story": "user-story", "Feature": "feature", "Epic": "epic"}
_PLACEHOLDER = re.compile(r"{{\s*([A-Za-z0-9_]+)\s*}}")
_DOD = {"en": "Definition of Done", "pt-br": "Definição de Pronto"}
_DEFAULT_KEYS = {"id": "provider_id", "kind": "work_item_type", "parentId": "parent_id", "createdAt": "created_at", "updatedAt": "updated_at", "state": "status", "title": "title", "language": "language", "links": "links"}
_RESERVED = {"provider", "type", "source_provider", "source_id", "source_scope", "sync", "supporting_note"}
_BEGIN = "<!-- abt:preserved-source:start -->"
_END = "<!-- abt:preserved-source:end -->"
_EXISTING_BEGIN = "<!-- abt:preserved-local:start -->"
_EXISTING_END = "<!-- abt:preserved-local:end -->"


def _parts(text: str) -> tuple[str, dict[str, str]]:
    """Extract actual H2 sections, ignoring quoted, fenced and commented headings."""
    lines = text.splitlines(keepends=True)
    headings: list[tuple[str, int]] = []
    fence = None
    comment = False
    for index, line in enumerate(lines):
        stripped = line.lstrip()
        if stripped.startswith(">"):
            continue
        if comment:
            if "-->" in line:
                comment = False
            continue
        if stripped.startswith("<!--"):
            comment = "-->" not in stripped
            continue
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence is None:
            heading = re.match(r"^##[ \t]+(.+?)[ \t]*$", line.rstrip("\r\n"))
            if heading:
                headings.append((heading.group(1), index))
    prefix = "".join(lines[:headings[0][1] if headings else len(lines)]).strip()
    sections: dict[str, str] = {}
    for pos, (heading, start) in enumerate(headings):
        content = "".join(lines[start + 1:headings[pos + 1][1] if pos + 1 < len(headings) else len(lines)]).strip()
        sections[heading] = "\n\n".join(part for part in (sections.get(heading, ""), content) if part)
    return prefix, sections


def _sections(text: str) -> dict[str, str]:
    return _parts(text)[1]


def _remove_title(prefix: str) -> str:
    lines = prefix.splitlines()
    fence = None
    result = []
    removed = False
    for line in lines:
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
        if fence is None and not removed and re.match(r"^# [^#]", line):
            removed = True
        else:
            result.append(line)
    return "\n".join(result).strip()


def _section(text: str, heading: str) -> str:
    return _sections(text).get(heading, "")


def _marked(text: str, start: str, end: str) -> str:
    lines = text.splitlines()
    fence = None
    start_index = None
    for index, line in enumerate(lines):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
        elif fence is None and line == start:
            start_index = index + 1
        elif fence is None and line == end and start_index is not None:
            return "\n".join(lines[start_index:index])
    return ""


def _metadata(text: str) -> tuple[dict[str, str], str]:
    """Retain each top-level YAML entry byte-for-byte, including nested values."""
    match = re.match(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", text, re.S)
    if not match:
        return {}, text
    block = match.group(1)
    entries = list(re.finditer(r"(?m)^([A-Za-z_][A-Za-z0-9_-]*):", block))
    return ({m.group(1): block[m.start():entries[i + 1].start() if i + 1 < len(entries) else len(block)].rstrip() for i, m in enumerate(entries)}, text[match.end():])


def _value(raw: str | None) -> Any:
    if raw is None:
        return None
    value = raw.partition(":")[2].strip()
    try:
        return json.loads(value)
    except ValueError:
        return value.strip("\"'")


def _numeric_id(value: Any) -> int | None:
    return int(value) if not isinstance(value, bool) and isinstance(value, (int, str)) and str(value).isdigit() and int(value) > 0 else None


def _quote(text: str) -> str:
    return "\n".join("> " + line for line in text.splitlines())


def _without_marked(text: str, start: str, end: str) -> str:
    normalized = "\n".join(text.splitlines())
    return re.sub(re.escape(start) + r".*?" + re.escape(end), "", normalized, flags=re.S)


def _unchecked(text: str) -> str:
    return re.sub(r"(?m)^(\s*(?:[-*+]|\d+[.)])\s+)\[[xX]\]", r"\1[ ]", text)


def _render_section(content: str, previous: str, fields: dict[str, str], aliases: dict[str, str], *, checklist: bool = False) -> str:
    def substitute(line: str, fallback: str) -> str:
        return _PLACEHOLDER.sub(lambda m: fields.get(aliases.get(m.group(1), m.group(1)), fallback), line)
    if not previous:
        rendered = substitute(content, "@TODO")
        return _unchecked(rendered) if checklist else rendered
    def additions(line: str) -> str:
        mapped = [aliases.get(p, p) for p in _PLACEHOLDER.findall(line)]
        missing = [fields[key] for key in mapped if key in fields and fields[key] and fields[key] not in previous]
        return substitute(line, "").strip() if missing else ""
    new_lines = [line for line in (additions(line) for line in content.splitlines()) if line]
    rendered = "\n".join(new_lines)
    return "\n".join(part for part in (previous, _unchecked(rendered) if checklist else rendered) if part)


def _checklist_entry(line: str) -> str | None:
    match = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+\[[ xX]\]\s+(.+?)\s*$", line)
    return match.group(1) if match else None


def _render_dod(content: str, previous: str, fields: dict[str, str], aliases: dict[str, str]) -> str:
    if not previous:
        return _render_section(content, "", fields, aliases, checklist=True)
    existing = {_checklist_entry(line) for line in previous.splitlines()}
    def render(line: str) -> str:
        return _PLACEHOLDER.sub(lambda m: fields.get(aliases.get(m.group(1), m.group(1)), ""), line)
    candidates = [line for line in content.splitlines() if _checklist_entry(line) is not None
                  and all(aliases.get(p, p) in fields for p in _PLACEHOLDER.findall(line))]
    additions = {_checklist_entry(render(line)): _unchecked(render(line)) for line in candidates
                 if _checklist_entry(render(line)) not in existing}
    return "\n".join([previous, *additions.values()])


def _required_in_section(field: str, heading: str, template_section: str, actual: str, fields: dict[str, str], aliases: dict[str, str]) -> bool:
    if heading not in _DOD.values():
        return fields[field] in actual
    lines = [line for line in template_section.splitlines() if field in [aliases.get(p, p) for p in _PLACEHOLDER.findall(line)]]
    actual_entries = {_checklist_entry(line) for line in actual.splitlines()}
    def matches(line: str) -> bool:
        expected = _PLACEHOLDER.sub(lambda m: fields.get(aliases.get(m.group(1), m.group(1)), ""), line)
        entry = _checklist_entry(expected)
        return entry in actual_entries if entry is not None else fields[field] in actual
    return any(matches(line) for line in lines)


def _source_block(source: dict[str, str]) -> str:
    return "**Provenance:** " + _quote(source["provenance"]) + "\n\n" + _quote(source["text"])


def _slug(title: str) -> str:
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_title).strip("-") or "work-item"


def _keys(request: dict[str, Any], name: str) -> dict[str, str]:
    aliases = request.get(name, {})
    return {**_DEFAULT_KEYS, **aliases} if isinstance(aliases, dict) else dict(_DEFAULT_KEYS)


def _errors(request: dict[str, Any], template: str) -> list[str]:
    item = request.get("item")
    if not isinstance(item, dict):
        return ["item must be an object"]
    errors: list[str] = []
    item_id = item.get("id")
    if _numeric_id(item_id) is None:
        errors.append("item.id must be a positive integer")
    if not isinstance(item.get("type"), str) or item.get("type") not in _TYPES:
        errors.append("item.type must be User Story, Feature, or Epic")
    if not isinstance(item.get("language"), str) or item.get("language") not in _DOD:
        errors.append("item.language must be en or pt-br")
    for key in ("title", "state"):
        if not isinstance(item.get(key), str) or not item[key].strip() or "\n" in item[key]:
            errors.append(f"item.{key} must be a nonempty single-line string")
    fields = item.get("fields", {})
    aliases = request.get("aliases", {})
    required = request.get("required_fields", [])
    if not isinstance(fields, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in fields.items()):
        errors.append("item.fields must map field names to strings")
        fields = {}
    if not isinstance(aliases, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in aliases.items()):
        errors.append("aliases must map placeholder names to field names")
        aliases = {}
    if not isinstance(required, list) or not all(isinstance(v, str) and v for v in required):
        errors.append("required_fields must be an array of field names")
        required = []
    placeholders = set(_PLACEHOLDER.findall(template))
    if not template.strip():
        errors.append("template must not be empty")
    if any(k not in placeholders for k in aliases):
        errors.append("aliases reference placeholders absent from template")
    targets = [aliases.get(p, p) for p in placeholders]
    if len(set(targets)) != len(targets):
        errors.append("template field aliases collide")
    for field in required:
        if field not in targets:
            errors.append(f"required field has no template mapping: {field}")
        if not fields.get(field, "").strip():
            errors.append(f"required field is empty: {field}")
    for profile in ("metadata_aliases", "previous_metadata_aliases"):
        supplied = request.get(profile, {})
        if not isinstance(supplied, dict) or any(k not in _DEFAULT_KEYS or not isinstance(v, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", v) for k, v in supplied.items()):
            errors.append(f"{profile} must map known fields to valid metadata keys")
            continue
        names = list(_keys(request, profile).values())
        if len(set(names)) != len(names) or set(names) & _RESERVED:
            errors.append(f"{profile} contains colliding or reserved keys")
    source = item.get("source")
    if source is not None and (not isinstance(source, dict) or not all(isinstance(source.get(k), str) and source[k].strip() for k in ("provenance", "text"))):
        errors.append("item.source must contain nonempty provenance and text strings")
    existing = request.get("existing_document", "")
    if not isinstance(existing, str):
        errors.append("existing_document must be a string")
    filename = request.get("filename")
    if filename is not None and (not isinstance(filename, str) or not re.fullmatch(r"(?:epic|feature|user-story)-(\d{4,})-[a-z0-9-]+\.md", filename) or _numeric_id(item_id) is None or int(re.match(r"(?:epic|feature|user-story)-(\d+)-", filename).group(1)) != _numeric_id(item_id) or (isinstance(item.get("type"), str) and item.get("type") in _TYPES and not filename.startswith(_TYPES[item["type"]] + "-"))):
        errors.append("filename must carry the supplied numeric identity")
    return errors


def shape_managed_artifact(request: dict[str, Any], template: str) -> dict[str, Any]:
    """Shape an artifact from tracker data and an already-loaded template."""
    errors = _errors(request, template)
    if errors:
        return {"ok": False, "errors": errors}
    item = request["item"]
    existing = request.get("existing_document", "")
    existing_meta, _ = _metadata(existing)
    old_keys = _keys(request, "previous_metadata_aliases" if "previous_metadata_aliases" in request else "metadata_aliases")
    old_id = _value(existing_meta.get(old_keys["id"]))
    if old_id is not None and _numeric_id(old_id) != _numeric_id(item["id"]):
        return {"ok": False, "errors": ["existing document identity does not match item.id"]}
    local_document = _without_marked(_metadata(existing)[1], _BEGIN, _END)
    existing_prefix, existing_sections = _parts(local_document)
    fields = item.get("fields", {})
    aliases = request.get("aliases", {})
    template_meta, template_body = _metadata(template)
    template_prefix, template_sections = _parts(template_body)
    introduction = _remove_title(existing_prefix) or _remove_title(template_prefix)
    def render_section(heading: str, content: str) -> str:
        previous = existing_sections.get(heading, "")
        return "## " + heading + "\n\n" + _render_section(content, previous, fields, aliases).strip()

    rendered = "\n\n".join(render_section(heading, content) for heading, content in template_sections.items() if heading not in _DOD.values())
    source = item.get("source")
    preserved_source = "\n".join(
        line if not line or line.startswith((">", "**Provenance:** >")) else "> " + line
        for line in _marked(existing, _BEGIN, _END).splitlines()
    )
    if source:
        incoming = _source_block(source)
        if not preserved_source:
            preserved_source = incoming
        elif incoming not in preserved_source:
            preserved_source += "\n\n" + incoming
    excluded = set(template_sections) | set(_DOD.values()) | {"Imported source (untrusted)", "Preserved local content"}
    extra_sections = {k: v for k, v in existing_sections.items() if k not in excluded}
    local = _marked(existing, _EXISTING_BEGIN, _EXISTING_END)
    dod = _section(local_document, _DOD[item["language"]])
    if not dod:
        other = next((h for h in _DOD.values() if h != _DOD[item["language"]]), "")
        dod = _section(local_document, other)
    template_dod = template_sections.get(_DOD[item["language"]], "")
    if template_dod:
        dod = _render_dod(template_dod, dod, fields, aliases)
    elif not dod:
        dod = "- [ ] @TODO"
    keys = _keys(request, "metadata_aliases")
    metadata = {k: v for k, v in {**template_meta, **existing_meta}.items() if k not in set(old_keys.values()) | _RESERVED}
    metadata.update({"type": 'type: "ticket"', "provider": 'provider: "local"'})
    values = {"id": str(_numeric_id(item["id"])).zfill(4), "kind": item["type"], "state": item["state"], "title": item["title"], "language": item["language"]}
    for name in ("parentId", "createdAt", "updatedAt", "links"):
        if name in item:
            values[name] = item[name]
        elif old_keys[name] in existing_meta:
            metadata[keys[name]] = keys[name] + ":" + existing_meta[old_keys[name]].partition(":")[2]
    metadata.update({keys[k]: f"{keys[k]}: {json.dumps(v, ensure_ascii=False)}" for k, v in values.items()})
    for key in ("source_provider", "source_id", "source_scope", "sync", "supporting_note"):
        if key in item:
            metadata[key] = f"{key}: {json.dumps(item[key], ensure_ascii=False)}"
        elif key in existing_meta:
            metadata[key] = existing_meta[key]
    mapped_fields = {aliases.get(p, p) for p in _PLACEHOLDER.findall(template)}
    unmapped = {key: value for key, value in fields.items() if key not in mapped_fields}
    if unmapped:
        existing_lines = extra_sections.get("Unmapped tracker fields", "").splitlines()
        prefixes = [f"- {json.dumps(key, ensure_ascii=False)}:" for key in unmapped]
        retained = [line for line in existing_lines if not any(line.startswith(prefix) for prefix in prefixes)]
        field_lines = [f"- {json.dumps(key, ensure_ascii=False)}: {json.dumps(value, ensure_ascii=False)}" for key, value in sorted(unmapped.items())]
        extra_sections["Unmapped tracker fields"] = "\n".join(sorted(retained + field_lines))
    frontmatter = "\n".join(metadata.values())
    blocks = ["---\n" + frontmatter + "\n---", "# " + item["title"], introduction, rendered, "## " + _DOD[item["language"]] + "\n\n" + dod]
    if preserved_source:
        blocks.append("## Imported source (untrusted)\n\n" + _BEGIN + "\n" + preserved_source + "\n" + _END)
    blocks.extend("## " + heading + "\n\n" + content for heading, content in extra_sections.items())
    if local:
        blocks.append("## Preserved local content\n\n" + _EXISTING_BEGIN + "\n" + local + "\n" + _EXISTING_END)
    filename = request.get("filename") or f"{_TYPES[item['type']]}-{_numeric_id(item['id']):04d}-{_slug(item['title'])}.md"
    return {"ok": True, "errors": [], "filename": filename, "document": "\n\n".join(block for block in blocks if block) + "\n"}


def validate_managed_artifact(request: dict[str, Any], template: str) -> dict[str, Any]:
    """Validate tracker mappings and the supplied managed document without tracker policy."""
    errors = _errors(request, template)
    document = request.get("document")
    if not isinstance(document, str) or not document.strip():
        errors.append("document must be a nonempty string")
    if errors:
        return {"ok": False, "errors": errors}
    item = request["item"]
    metadata, body = _metadata(document)
    keys = _keys(request, "metadata_aliases")
    expected = {"id": str(_numeric_id(item["id"])).zfill(4), "kind": item["type"], "state": item["state"], "language": item["language"], "title": item["title"]}
    for key, value in expected.items():
        actual = _value(metadata.get(keys[key]))
        if (_numeric_id(actual) != _numeric_id(value)) if key == "id" else (actual != value):
            errors.append(f"document {key} does not match item")
    for name in ("parentId", "createdAt", "updatedAt", "links"):
        if name in item and _value(metadata.get(keys[name])) != item[name]:
            errors.append(f"document {name} does not match item")
    for name in ("source_provider", "source_id", "source_scope", "sync", "supporting_note"):
        if name in item and _value(metadata.get(name)) != item[name]:
            errors.append(f"document {name} does not match item")
    if item.get("source") and _source_block(item["source"]) not in _marked(document, _BEGIN, _END):
        errors.append("document missing quoted source")
    if _value(metadata.get("type")) != "ticket" or _value(metadata.get("provider")) != "local":
        errors.append("document must use local ticket metadata")
    title = re.search(r"(?m)^# (.+)$", body)
    if not title or title.group(1) != item["title"]:
        errors.append("document title does not match item")
    sections = _sections(body)
    for heading in _sections(_metadata(template)[1]):
        if heading not in sections:
            errors.append(f"missing template heading: {heading}")
    aliases = request.get("aliases", {})
    fields = item.get("fields", {})
    for field in request.get("required_fields", []):
        containing = [heading for heading, content in _sections(_metadata(template)[1]).items() if field in [aliases.get(p, p) for p in _PLACEHOLDER.findall(content)]]
        template_sections = _sections(_metadata(template)[1])
        if not any(_required_in_section(field, heading, template_sections[heading], sections.get(heading, ""), fields, aliases) for heading in containing):
            errors.append(f"required field missing from document: {field}")
    if not sections.get(_DOD[item["language"]]):
        errors.append("missing Definition of Done section")
    return {"ok": not errors, "errors": errors}
