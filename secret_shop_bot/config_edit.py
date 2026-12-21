"""Change a few scalar values in config.yaml without touching anything else: comments, order, blank lines,
quoting and line endings stay as they were. Only `section: key: value` pairs at the first nesting level are
supported, which is all the interface saves (stop.*, input.backend).

The result is validated with the normal loader before it replaces the file; on any problem the original is
left untouched. A copy of the previous version is kept as config.yaml.bak.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from secret_shop_bot.config import ConfigError, load_config

SECTION_RE = re.compile(r"^([A-Za-z_][\w-]*):\s*(#.*)?$")
KEY_RE = re.compile(r"^(?P<indent>[ \t]+)(?P<key>[A-Za-z_][\w-]*):(?P<rest>.*)$")
SAFE_PLAIN = re.compile(r"^[A-Za-z0-9_.+\-]+$")


def format_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if SAFE_PLAIN.match(text) and text.lower() not in {"true", "false", "yes", "no", "on", "off", "null", "~"}:
        return text
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _split_value_comment(rest: str) -> tuple[str, str, str]:
    """' 3000   # note' -> (' 3000', '   ', '# note'). Handles quoted values containing '#'."""
    body = rest.lstrip(" \t")
    lead = rest[: len(rest) - len(body)]
    if body.startswith(("'", '"')):
        q = body[0]
        i = 1
        while i < len(body):
            if body[i] == "\\" and q == '"':
                i += 2
                continue
            if body[i] == q:
                if q == "'" and i + 1 < len(body) and body[i + 1] == "'":
                    i += 2
                    continue
                break
            i += 1
        value_end = min(i + 1, len(body))
    else:
        m = re.search(r"(^|[ \t])#", body)
        value_end = m.start() if m else len(body)
        value_end = len(body[:value_end].rstrip(" \t"))
    after = body[value_end:]
    comment = after.lstrip(" \t")
    gap = after[: len(after) - len(comment)]
    return lead + body[:value_end], gap, comment


def _replace_value(indent: str, key: str, rest: str, value: Any) -> str:
    old, gap, comment = _split_value_comment(rest)
    new_value = format_value(value)
    head = f"{indent}{key}:" + (f" {new_value}" if new_value else "")
    if not comment:
        return head
    # keep the comment in the same column when there's room
    column = len(f"{indent}{key}:{old}{gap}")
    return head + " " * max(column - len(head), 1) + comment


def set_values(text: str, updates: dict[tuple[str, str], Any]) -> str:
    """Return text with each (section, key) set to its value. Missing keys/sections are added."""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    for (section, key), value in updates.items():
        start = next((i for i, ln in enumerate(lines)
                      if (m := SECTION_RE.match(ln)) and m.group(1) == section), None)
        if start is None:
            if lines and lines[-1].strip():
                lines.append("")
            lines += [f"{section}:", f"  {key}:" + (f" {format_value(value)}" if value is not None else "")]
            continue
        end = len(lines)
        for i in range(start + 1, len(lines)):
            ln = lines[i]
            if ln.strip() and not ln.startswith((" ", "\t", "#")):
                end = i
                break
        indent, found = None, None
        for i in range(start + 1, end):
            m = KEY_RE.match(lines[i])
            if not m:
                continue
            if indent is None:
                indent = m.group("indent")
            if m.group("indent") == indent and m.group("key") == key:
                found = i
                break
        if found is not None:
            m = KEY_RE.match(lines[found])
            lines[found] = _replace_value(m.group("indent"), key, m.group("rest"), value)
        else:
            last = max((i for i in range(start + 1, end) if lines[i].strip() and not lines[i].lstrip().startswith("#")),
                       default=start)
            lines.insert(last + 1, f"{indent or '  '}{key}:" + (f" {format_value(value)}" if value is not None else ""))
    return newline.join(lines) + (newline if text.endswith(("\n", "\r\n")) or not text else "")


def save_values(path: str | Path, updates: dict[tuple[str, str], Any]) -> None:
    """Apply updates to the file, validate the result and replace the file (keeping a .bak)."""
    path = Path(path)
    raw = path.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    new_text = set_values(text, updates)
    if new_text == text:
        return
    data = (b"\xef\xbb\xbf" if bom else b"") + new_text.encode("utf-8")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    try:
        cfg = load_config(tmp)  # same checks as at startup: a broken file never replaces a good one
        wrong = [f"{s}.{k}" for (s, k), v in updates.items() if getattr(getattr(cfg, s), k) != v]
        if wrong:
            raise ConfigError(f"valores não gravados corretamente: {', '.join(wrong)}")
    except ConfigError as e:
        tmp.unlink(missing_ok=True)
        raise ConfigError(f"o arquivo ficaria inválido, nada foi salvo: {e}") from None
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    path.with_name(path.name + ".bak").write_bytes(raw)
    os.replace(tmp, path)
