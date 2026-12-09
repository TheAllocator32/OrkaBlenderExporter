from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
import re


WPO_SINGLELINE = 1 << 0
WPO_ANTI_REDUNDANT = 1 << 1
WPO_USE_EQUALS_SEPARATOR = 1 << 2
WPO_TIDY = 1 << 3
WPO_NO_WHITESPACES = 1 << 4
WPO_TRIM_QUOTES = 1 << 5

DEFAULT_EXPORT_OPTIONS = WPO_TRIM_QUOTES


@dataclass
class WhaleMLScalar:
    value: str
    valid: bool = True
    was_quoted: bool = False

    @classmethod
    def from_python(cls, value) -> "WhaleMLScalar":
        if isinstance(value, bool):
            return cls("true" if value else "false")
        if isinstance(value, int):
            return cls(str(value))
        if isinstance(value, float):
            return cls(_format_float(value))
        return cls(str(value), True, _should_serialize_quoted(str(value)))


@dataclass
class WhaleMLNode:
    value: WhaleMLScalar | None = None
    items: list[WhaleMLScalar | "WhaleMLNode"] | None = None
    explicit_list: bool = False
    children: OrderedDict[str, "WhaleMLNode"] = field(default_factory=OrderedDict)

    def set(self, path: str, value) -> None:
        parts = [part for part in path.split(".") if part]
        if not parts:
            raise ValueError("WhaleML path must not be empty")

        node = self
        for part in parts[:-1]:
            node = node.children.setdefault(part, WhaleMLNode())

        leaf = parts[-1]
        replacement = _node_from_python(value)
        existing = node.children.get(leaf)
        if existing is not None and existing.children:
            replacement.children.update(existing.children)
        node.children[leaf] = replacement

    def get(self, path: str) -> "WhaleMLNode | None":
        node = self
        for part in [part for part in path.split(".") if part]:
            node = node.children.get(part)
            if node is None:
                return None
        return node

    def get_value(self, path: str, default=None):
        node = self.get(path)
        if node is None or node.value is None or not node.value.valid:
            return default
        return node.value.value

    def get_values(self, path: str) -> list[str]:
        node = self.get(path)
        if node is None:
            return []
        if node.items is None:
            return [node.value.value] if node.value and node.value.valid else []
        out: list[str] = []
        for item in node.items:
            if isinstance(item, WhaleMLScalar):
                out.append(item.value)
        return out

    def child_names(self, path: str = "") -> list[str]:
        node = self.get(path) if path else self
        if node is None:
            return []
        return list(node.children.keys())

    def ensure_path(self, path: str) -> "WhaleMLNode":
        node = self
        for part in [part for part in path.split(".") if part]:
            node = node.children.setdefault(part, WhaleMLNode())
        return node

    def dumps(self, options: int = DEFAULT_EXPORT_OPTIONS) -> str:
        return WhaleMLSerializer.serialize(self, options)


class WhaleMLParser:
    @staticmethod
    def parse(data: str) -> WhaleMLNode:
        root = WhaleMLNode()
        path_stack: list[str] = []
        for indent, statement in _preprocess(data):
            sep = _find_top_level_separator(statement)
            if sep is None:
                key_path = statement.strip()
                raw_value = None
            else:
                key_path = statement[:sep].strip()
                raw_value = statement[sep + 1 :].strip()
            if not key_path or key_path.endswith(".") or ".." in key_path:
                continue

            if indent > len(path_stack):
                indent = len(path_stack)
            if len(path_stack) > indent:
                del path_stack[indent:]
            if indent > 0 and path_stack[indent - 1]:
                key_path = f"{path_stack[indent - 1]}.{key_path}"
            if len(path_stack) == indent:
                path_stack.append(key_path)
            else:
                path_stack[indent] = key_path

            if raw_value is None:
                root.ensure_path(key_path)
            else:
                node = _parse_value(raw_value)
                existing = root.get(key_path)
                if existing is not None:
                    node.children.update(existing.children)
                root.set(key_path, node)
        return root


class WhaleMLSerializer:
    @staticmethod
    def serialize(root: WhaleMLNode, options: int = DEFAULT_EXPORT_OPTIONS) -> str:
        if options & WPO_SINGLELINE:
            options &= ~WPO_ANTI_REDUNDANT
            options &= ~WPO_TIDY

        if options & WPO_ANTI_REDUNDANT:
            lines: list[str] = []
            _append_anti_redundant(root, 0, lines, options)
            if options & WPO_SINGLELINE:
                separator = ";" if options & WPO_NO_WHITESPACES else "; "
                return separator.join(line for line in lines if line)
            return "\n".join(lines) + ("\n" if lines else "")

        entries: list[tuple[str, WhaleMLNode]] = []
        _collect_entries(root, "", entries)
        if not entries:
            return ""

        lines: list[str] = []
        previous_group = ""
        for index, (path, node) in enumerate(entries):
            group = path.split(".", 1)[0]
            if index and (options & WPO_TIDY) and group != previous_group:
                lines.append("")
            lines.append(_serialize_entry(path, node, options))
            previous_group = group

        if options & WPO_SINGLELINE:
            separator = ";" if options & WPO_NO_WHITESPACES else "; "
            return separator.join(line for line in lines if line)
        return "\n".join(lines) + "\n"


def parse(data: str) -> WhaleMLNode:
    return WhaleMLParser.parse(data)


def dumps(root: WhaleMLNode, options: int = DEFAULT_EXPORT_OPTIONS) -> str:
    return WhaleMLSerializer.serialize(root, options)


def _node_from_python(value) -> WhaleMLNode:
    if isinstance(value, WhaleMLNode):
        return value
    if isinstance(value, (list, tuple)):
        return WhaleMLNode(
            items=[
                item if isinstance(item, WhaleMLNode) else WhaleMLScalar.from_python(item)
                for item in value
            ],
            explicit_list=True,
        )
    return WhaleMLNode(value=WhaleMLScalar.from_python(value))


def _preprocess(data: str) -> list[tuple[int, str]]:
    statements: list[tuple[int, str]] = []
    for raw_line in data.splitlines():
        line = _strip_comment(_normalize_smart_quotes(raw_line))
        if not line.strip():
            continue

        indent = _indent_level(line)
        for segment in _split_top_level(line, ";"):
            compact = _remove_whitespace_outside_quotes(segment)
            if compact:
                statements.append((indent, compact))
    return statements


def _parse_value(raw_value: str) -> WhaleMLNode:
    raw_value = raw_value.strip()
    if _is_wrapped_list(raw_value):
        return _parse_list(raw_value[1:-1])
    if _has_top_level(raw_value, ","):
        return _parse_list(raw_value)

    value, quoted = _parse_scalar(raw_value)
    return WhaleMLNode(value=WhaleMLScalar(value, True, quoted))


def _parse_list(raw: str) -> WhaleMLNode:
    node = WhaleMLNode(items=[], explicit_list=True)
    for token in _split_top_level(raw, ","):
        token = token.strip()
        if not token:
            continue
        if _is_wrapped_list(token):
            node.items.append(_parse_list(token[1:-1]))
        else:
            value, quoted = _parse_scalar(token)
            node.items.append(WhaleMLScalar(value, True, quoted))
    return node


def _parse_scalar(raw: str) -> tuple[str, bool]:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in {"'", '"'}:
        quote = raw[0]
        return _unescape_quoted(raw[1:-1], quote), True
    return raw, False


def _collect_entries(node: WhaleMLNode, prefix: str, entries: list[tuple[str, WhaleMLNode]]) -> None:
    for key, child in node.children.items():
        path = f"{prefix}.{key}" if prefix else key
        if _has_payload(child):
            entries.append((path, child))
        _collect_entries(child, path, entries)


def _append_anti_redundant(node: WhaleMLNode, indent: int, lines: list[str], options: int) -> None:
    indentation = " " * (indent * 4)
    for key, child in node.children.items():
        if _has_payload(child):
            lines.append(f"{indentation}{_serialize_entry(key, child, options)}")
            if child.children:
                _append_anti_redundant(child, indent + 1, lines, options)
        elif child.children:
            lines.append(f"{indentation}{key}")
            _append_anti_redundant(child, indent + 1, lines, options)


def _has_payload(node: WhaleMLNode) -> bool:
    return node.value is not None or node.items is not None or node.explicit_list


def _serialize_entry(path: str, node: WhaleMLNode, options: int) -> str:
    separator_char = "=" if options & WPO_USE_EQUALS_SEPARATOR else ":"
    separator = separator_char if options & WPO_NO_WHITESPACES else f" {separator_char} "
    return f"{path}{separator}{_serialize_payload(node, options)}"


def _serialize_payload(node: WhaleMLNode, options: int) -> str:
    if node.items is not None:
        return _serialize_list(node.items, False, options)
    if node.value is None:
        return ""
    return _serialize_scalar(node.value, options)


def _serialize_list(items: list[WhaleMLScalar | WhaleMLNode], wrapped: bool, options: int) -> str:
    separator = "," if options & WPO_NO_WHITESPACES else ", "
    values: list[str] = []
    for item in items:
        if isinstance(item, WhaleMLNode):
            values.append(_serialize_list(item.items or [], True, options))
        else:
            values.append(_serialize_scalar(item, options))
    body = separator.join(values)
    return f"[{body}]" if wrapped else body


def _serialize_scalar(scalar: WhaleMLScalar, options: int) -> str:
    value = scalar.value
    force_quote = scalar.was_quoted
    if force_quote and options & WPO_TRIM_QUOTES and _can_trim_quotes(value):
        force_quote = False
    if not force_quote and not _should_serialize_quoted(value):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _format_float(value: float) -> str:
    value = float(value)
    if abs(value) >= 0.00001:
        rounded = round(value, 6)
        if abs(value - rounded) < 0.000001:
            value = rounded
    text = f"{value:.6g}"
    return "0" if text == "-0" else text


def _should_serialize_quoted(value: str) -> bool:
    if value == "":
        return True
    if re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?", value):
        return False
    if value.lower() in {"true", "false"}:
        return False
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        return False
    return True


def _can_trim_quotes(value: str) -> bool:
    return bool(value) and not any(ch.isspace() or ch in ",[];" for ch in value) and "//" not in value


def _find_top_level_separator(line: str) -> int | None:
    in_quotes = False
    quote = ""
    depth = 0
    for index, char in enumerate(line):
        if char in {"'", '"'} and not _is_escaped(line, index) and (not quote or quote == char):
            in_quotes = not in_quotes
            quote = char if in_quotes else ""
            continue
        if in_quotes:
            continue
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
        elif depth == 0 and char in {":", "="}:
            return index
    return None


def _split_top_level(text: str, separator: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    in_quotes = False
    quote = ""
    depth = 0
    for index, char in enumerate(text):
        if char in {"'", '"'} and not _is_escaped(text, index) and (not quote or quote == char):
            in_quotes = not in_quotes
            quote = char if in_quotes else ""
        elif not in_quotes:
            if char == "[":
                depth += 1
            elif char == "]":
                depth -= 1
            elif char == separator and depth == 0:
                parts.append("".join(current))
                current = []
                continue
        current.append(char)
    parts.append("".join(current))
    return parts


def _strip_comment(line: str) -> str:
    in_quotes = False
    quote = ""
    out: list[str] = []
    for index, char in enumerate(line):
        if char in {"'", '"'} and not _is_escaped(line, index) and (not quote or quote == char):
            in_quotes = not in_quotes
            quote = char if in_quotes else ""
        if not in_quotes and char == "/" and index + 1 < len(line) and line[index + 1] == "/":
            break
        out.append(char)
    return "".join(out)


def _remove_whitespace_outside_quotes(text: str) -> str:
    in_quotes = False
    quote = ""
    out: list[str] = []
    for index, char in enumerate(text):
        if char in {"'", '"'} and not _is_escaped(text, index) and (not quote or quote == char):
            in_quotes = not in_quotes
            quote = char if in_quotes else ""
        if not in_quotes and char.isspace():
            continue
        if not in_quotes and char == "=":
            out.append(":")
        else:
            out.append(char)
    return "".join(out)


def _is_wrapped_list(value: str) -> bool:
    if len(value) < 2 or value[0] != "[" or value[-1] != "]":
        return False
    depth = 0
    in_quotes = False
    quote = ""
    for index, char in enumerate(value):
        if char in {"'", '"'} and not _is_escaped(value, index) and (not quote or quote == char):
            in_quotes = not in_quotes
            quote = char if in_quotes else ""
            continue
        if in_quotes:
            continue
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0 and index != len(value) - 1:
                return False
    return depth == 0


def _has_top_level(value: str, char: str) -> bool:
    return len(_split_top_level(value, char)) > 1


def _indent_level(line: str) -> int:
    spaces = 0
    level = 0
    for char in line:
        if char == "\t":
            level += 1
            spaces = 0
        elif char == " ":
            spaces += 1
            if spaces == 4:
                level += 1
                spaces = 0
        else:
            break
    return level


def _is_escaped(text: str, index: int) -> bool:
    backslashes = 0
    pos = index - 1
    while pos >= 0 and text[pos] == "\\":
        backslashes += 1
        pos -= 1
    return backslashes % 2 == 1


def _unescape_quoted(value: str, quote: str) -> str:
    out: list[str] = []
    escaping = False
    for char in value:
        if escaping:
            if char in {quote, "\\"}:
                out.append(char)
            else:
                out.append("\\")
                out.append(char)
            escaping = False
        elif char == "\\":
            escaping = True
        else:
            out.append(char)
    if escaping:
        out.append("\\")
    return "".join(out)


def _normalize_smart_quotes(value: str) -> str:
    return (
        value.replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
    )
