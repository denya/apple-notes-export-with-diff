"""HTML generation for Apple Notes attribute runs."""

from __future__ import annotations

from dataclasses import dataclass, field
from html import escape
from typing import Any


@dataclass
class Node:
    tag: str | None = None
    attrs: dict[str, str] = field(default_factory=dict)
    children: list[Node | str] = field(default_factory=list)
    parent: Node | None = None

    def add_child(self, child: Node | str) -> Node | None:
        if isinstance(child, Node):
            child.parent = self
            self.children.append(child)
            return child
        self.children.append(child)
        return None

    @property
    def last_element_child(self) -> Node | None:
        for child in reversed(self.children):
            if isinstance(child, Node):
                return child
        return None

    def ancestors(self) -> list[Node]:
        out = []
        cur = self.parent
        while cur:
            out.append(cur)
            cur = cur.parent
        return out

    def find_last_innermost(self, tag: str) -> Node | None:
        last_match = None

        def walk(node: Node) -> None:
            nonlocal last_match
            for child in node.children:
                if isinstance(child, Node):
                    walk(child)
            if node.tag == tag:
                # if it has no descendant with same tag
                def has_descendant_tag(n: Node, t: str) -> bool:
                    for c in n.children:
                        if isinstance(c, Node):
                            if c.tag == t or has_descendant_tag(c, t):
                                return True
                    return False

                if not has_descendant_tag(node, tag):
                    last_match = node

        walk(self)
        return last_match

    def find_last_with_attr(self, key: str, value: str) -> Node | None:
        last_match = None

        def walk(node: Node) -> None:
            nonlocal last_match
            for child in node.children:
                if isinstance(child, Node):
                    walk(child)
            if node.attrs.get(key) == value:
                last_match = node

        walk(self)
        return last_match

    def has_ancestor_tag(self, tag: str) -> bool:
        return any(ancestor.tag == tag for ancestor in self.ancestors())

    def to_html(self) -> str:
        if self.tag is None:
            return "".join(
                child.to_html() if isinstance(child, Node) else escape(child)
                for child in self.children
            )
        attrs_str = "".join(
            f' {escape(k)}="{escape(v)}"' for k, v in self.attrs.items() if v is not None
        )
        if self.tag == "br":
            return f"<br{attrs_str}>"
        inner = "".join(
            child.to_html() if isinstance(child, Node) else escape(child) for child in self.children
        )
        return f"<{self.tag}{attrs_str}>{inner}</{self.tag}>"


def render_html(value: Any) -> str:
    if isinstance(value, Node):
        return value.to_html()
    if value is None:
        return ""
    return str(value)


@dataclass
class ParagraphStyleWrapper:
    paragraph_style: Any

    def style_type(self) -> int | None:
        if self.paragraph_style is None:
            return None
        if self.paragraph_style.HasField("style_type"):
            return self.paragraph_style.style_type
        return None

    def alignment(self) -> int | None:
        if self.paragraph_style is None:
            return None
        if self.paragraph_style.HasField("alignment"):
            return self.paragraph_style.alignment
        return None

    def indent_amount(self) -> int | None:
        if self.paragraph_style is None:
            return None
        if self.paragraph_style.HasField("indent_amount"):
            return self.paragraph_style.indent_amount
        return None

    def block_quote(self) -> int | None:
        if self.paragraph_style is None:
            return None
        if self.paragraph_style.HasField("block_quote"):
            return self.paragraph_style.block_quote
        return None

    def checklist(self) -> Any | None:
        if self.paragraph_style is None:
            return None
        if self.paragraph_style.HasField("checklist"):
            return self.paragraph_style.checklist
        return None

    def normalized_indent_amount(self) -> int:
        indent = int(self.indent_amount() or 0)
        if self.block_quote() == 1:
            indent += 1
        return indent


@dataclass
class AttributeRunWrapper:
    run: Any
    previous_run: AttributeRunWrapper | None = None
    next_run: AttributeRunWrapper | None = None
    tag_is_open: bool = False

    def paragraph_style(self) -> ParagraphStyleWrapper | None:
        if self.run is None or not self.run.HasField("paragraph_style"):
            return None
        return ParagraphStyleWrapper(self.run.paragraph_style)

    def font(self) -> Any | None:
        if self.run is None or not self.run.HasField("font"):
            return None
        return self.run.font

    def has_style_type(self) -> bool:
        style = self.paragraph_style()
        return style is not None and style.style_type() is not None

    def same_style(self, other: AttributeRunWrapper | None) -> bool:
        if not other:
            return False
        same_paragraph = self._paragraph_style_equal(other)
        same_font = self.font() == other.font()
        same_font_weight = self.run.font_weight == other.run.font_weight
        same_underlined = self.run.underlined == other.run.underlined
        same_strike = self.run.strikethrough == other.run.strikethrough
        same_superscript = self.run.superscript == other.run.superscript
        same_link = self.run.link == other.run.link
        same_color = self.run.color == other.run.color
        same_attachment = self.run.attachment_info == other.run.attachment_info
        same_block_quote = self.is_block_quote() == other.is_block_quote()
        same_emphasis = self.run.emphasis_style == other.run.emphasis_style
        no_attachment = not self.run.HasField("attachment_info")
        return (
            same_paragraph
            and same_font
            and same_font_weight
            and same_underlined
            and same_strike
            and same_superscript
            and same_link
            and same_color
            and same_attachment
            and no_attachment
            and same_block_quote
            and same_emphasis
        )

    def _paragraph_style_equal(self, other: AttributeRunWrapper) -> bool:
        ps = self.paragraph_style()
        other_ps = other.paragraph_style()
        if ps is None or other_ps is None:
            return ps is other_ps
        return (
            ps.style_type() == other_ps.style_type()
            and ps.alignment() == other_ps.alignment()
            and ps.indent_amount() == other_ps.indent_amount()
            and self._checklist_equal(ps.checklist(), other_ps.checklist())
        )

    def _checklist_equal(self, a: Any | None, b: Any | None) -> bool:
        if a is None or b is None:
            return a is b
        return a.uuid == b.uuid and a.done == b.done

    def same_style_type_previous(self) -> bool:
        return self.same_style_type(self.previous_run)

    def same_style_type_next(self) -> bool:
        return self.same_style_type(self.next_run)

    def same_style_type(self, other: AttributeRunWrapper | None) -> bool:
        if not other:
            return False
        if other.has_style_type() and not self.has_style_type():
            return False
        if not other.has_style_type() and self.has_style_type():
            return False
        if not other.has_style_type() and not self.has_style_type():
            return True
        ps = self.paragraph_style()
        other_ps = other.paragraph_style()
        if not ps or not other_ps:
            return False
        if other_ps.indent_amount() != ps.indent_amount():
            return False
        if other_ps.block_quote() != ps.block_quote():
            return False
        if self.is_checkbox() and other.is_checkbox():
            if other_ps.checklist() and ps.checklist():
                if other_ps.checklist().uuid != ps.checklist().uuid:
                    return False
        return other_ps.style_type() == ps.style_type()

    def is_checkbox(self) -> bool:
        ps = self.paragraph_style()
        return bool(ps and ps.style_type() == 103)

    def is_numbered_list(self) -> bool:
        ps = self.paragraph_style()
        return bool(ps and ps.style_type() == 102)

    def is_dotted_list(self) -> bool:
        ps = self.paragraph_style()
        return bool(ps and ps.style_type() == 100)

    def is_dashed_list(self) -> bool:
        ps = self.paragraph_style()
        return bool(ps and ps.style_type() == 101)

    def is_block_quote(self) -> bool:
        ps = self.paragraph_style()
        return bool(ps and ps.block_quote() == 1)

    def is_any_list(self) -> bool:
        return (
            self.is_numbered_list()
            or self.is_dotted_list()
            or self.is_dashed_list()
            or self.is_checkbox()
        )

    def total_indent(self) -> int:
        if hasattr(self, "_indent"):
            return self._indent
        indent = 0
        ps = self.paragraph_style()
        my_indent = int(ps.indent_amount() or 0) if ps else 0
        if not self.previous_run:
            indent = my_indent
        else:
            indent = my_indent + self.previous_run.total_indent()
        self._indent = indent
        return indent

    def _open_html_tag(self, node: Node, tag: str, attrs: dict[str, str] | None = None) -> Node:
        child = Node(tag=tag, attrs=attrs or {})
        node.add_child(child)
        return child

    def _add_text_style_html(self, node: Node, text: str) -> None:
        active = node
        font_weight = self.run.font_weight if self.run.HasField("font_weight") else None
        if font_weight is not None:
            if font_weight == 1:
                if active.tag not in {"h1", "h2", "h3"}:
                    active = self._open_html_tag(active, "b")
            elif font_weight == 2:
                active = self._open_html_tag(active, "i")
            elif font_weight == 3:
                if active.tag not in {"h1", "h2", "h3"}:
                    active = self._open_html_tag(active, "b")
                active = self._open_html_tag(active, "i")

        if self.run.HasField("underlined") and self.run.underlined == 1:
            active = self._open_html_tag(active, "u")
        if self.run.HasField("strikethrough") and self.run.strikethrough == 1:
            active = self._open_html_tag(active, "s")
        if self.run.HasField("superscript") and self.run.superscript == 1:
            active = self._open_html_tag(active, "sup")
        if self.run.HasField("superscript") and self.run.superscript == -1:
            active = self._open_html_tag(active, "sub")

        style_attrs = {}
        if self.run.HasField("font"):
            font = self.run.font
            if font.font_name:
                safe_name = font.font_name.replace("'", "\\'")
                style_attrs["font-family"] = f"'{safe_name}'"
            if font.point_size and font.point_size != 0:
                style_attrs["font-size"] = f"{font.point_size}px"
        if self.run.HasField("color"):
            color = self.run.color
            red = round(color.red * 255)
            green = round(color.green * 255)
            blue = round(color.blue * 255)
            style_attrs["color"] = f"#{red:02X}{green:02X}{blue:02X}"
        if self.run.HasField("emphasis_style"):
            emphasis_style = self.run.emphasis_style
            if emphasis_style == 1:
                style_attrs["color"] = "#FF00FF"
                style_attrs["background-color"] = "#BA55D333"
            elif emphasis_style == 2:
                style_attrs["color"] = "#FF4081"
                style_attrs["background-color"] = "#D5000044"
            elif emphasis_style == 3:
                style_attrs["color"] = "#FBC02D"
                style_attrs["background-color"] = "#FF6F0022"
            elif emphasis_style == 4:
                style_attrs["color"] = "#8DE5DB"
                style_attrs["background-color"] = "#289C8ECC"
            elif emphasis_style == 5:
                style_attrs["color"] = "#BBDEFB"
                style_attrs["background-color"] = "#2196F3"
        if style_attrs:
            style_value = "; ".join(f"{k}: {v}" for k, v in style_attrs.items())
            active = self._open_html_tag(active, "span", {"style": style_value})

        if self.run.HasField("link") and self.run.link:
            active = self._open_html_tag(active, "a", {"href": self.run.link, "target": "_blank"})

        text = text.replace("\u0000", "\u2400")
        active.add_child(text)

    def _add_html_text(self, node: Node, text: str) -> None:
        parts = []
        current = ""
        for ch in text:
            if ch in {"\n", "\u2028"}:
                if current:
                    parts.append(current)
                    current = ""
                parts.append(ch)
            else:
                current += ch
        if current:
            parts.append(current)

        for part in parts:
            if part == "\u2028":
                node.add_child(Node(tag="br"))
            elif part == "\n":
                if node.tag == "pre" or node.has_ancestor_tag("pre"):
                    node.add_child("\n")
                else:
                    node.add_child(Node(tag="br"))
            else:
                if part:
                    self._add_text_style_html(node, part)

    def _open_alignment_tag(self, node: Node) -> Node:
        ps = self.paragraph_style()
        if not ps:
            return node
        style_attrs = {}
        alignment = ps.alignment()
        if alignment == 1:
            style_attrs["text-align"] = "center"
        elif alignment == 2:
            style_attrs["text-align"] = "right"
        elif alignment == 3:
            style_attrs["text-align"] = "justify"
        if style_attrs:
            return self._open_html_tag(
                node, "div", {"style": "; ".join(f"{k}: {v}" for k, v in style_attrs.items())}
            )
        return node

    def _open_block_tag(self, node: Node) -> Node:
        ps = self.paragraph_style()
        if ps and not self.same_style_type_previous() and ps.style_type() is not None:
            style_type = ps.style_type()
            if style_type == 0:
                return self._open_html_tag(node, "h1")
            if style_type == 1:
                return self._open_html_tag(node, "h2")
            if style_type == 2:
                return self._open_html_tag(node, "h3")
            if style_type == 4:
                return self._open_html_tag(node, "pre")
        return node

    def _open_indent_tag(self, node: Node) -> Node:
        ps = self.paragraph_style()
        tag_name = None
        tag_attrs: dict[str, str] = {}
        if ps:
            if ps.style_type() == 102:
                tag_name = "ol"
            elif ps.style_type() == 100:
                tag_name = "ul"
                tag_attrs = {"class": "dotted"}
            elif ps.style_type() == 101:
                tag_name = "ul"
                tag_attrs = {"class": "dashed"}
            elif ps.style_type() == 103:
                tag_name = "ul"
                tag_attrs = {"class": "checklist"}
            else:
                if ps.normalized_indent_amount() > 0 and node.tag != "pre":
                    tag_name = "blockquote"
                    if self.is_block_quote() and ps.normalized_indent_amount() == 1:
                        tag_attrs = {"class": "block-quote"}

        if not tag_name:
            return node

        indent_amount = ps.normalized_indent_amount() if ps else 0
        previous_indent_amount = (
            self.previous_run.paragraph_style().normalized_indent_amount()
            if self.previous_run and self.previous_run.paragraph_style()
            else 0
        )

        active = node
        previous_style_type = None
        if self.previous_run and self.previous_run.paragraph_style():
            previous_style_type = self.previous_run.paragraph_style().style_type()
        if (
            ps and previous_style_type is not None and ps.style_type() == previous_style_type
        ) or indent_amount > 0:
            if indent_amount > previous_indent_amount or (
                indent_amount == previous_indent_amount
                and self.previous_run
                and self.previous_run.tag_is_open
            ):
                child_tag_name = "li" if tag_name != "blockquote" else "blockquote"
                last = active.last_element_child
                if last:
                    found = last.find_last_innermost(child_tag_name)
                    if found:
                        active = found
            else:
                last = active.last_element_child
                if last:
                    found = last.find_last_with_attr(
                        "data-apple-notes-indent-amount", str(indent_amount)
                    )
                    if found:
                        active = found

        current_indent_attr = active.attrs.get("data-apple-notes-indent-amount")
        if current_indent_attr is None:
            for ancestor in active.ancestors():
                if "data-apple-notes-indent-amount" in ancestor.attrs:
                    current_indent_attr = ancestor.attrs.get("data-apple-notes-indent-amount")
                    break

        if current_indent_attr is not None:
            indent_start = int(current_indent_attr) + 1
        elif tag_name == "blockquote":
            indent_start = 1
        else:
            indent_start = 0

        for level in range(indent_start, indent_amount + 1):
            level_attrs = dict(tag_attrs)
            level_attrs["data-apple-notes-indent-amount"] = str(level)
            if tag_name != "blockquote":
                if level > indent_start:
                    active = self._open_html_tag(active, "li")
                if level != indent_amount:
                    level_attrs["class"] = "none"
            active = self._open_html_tag(active, tag_name, level_attrs)
        return active

    def _add_list_text(self, node: Node, text: str) -> None:
        li_attrs = {}
        if self.is_checkbox():
            checklist = self.paragraph_style().checklist()
            if checklist:
                li_attrs["class"] = "checked" if checklist.done == 1 else "unchecked"
        parts = text.split("\n")
        for idx, part in enumerate(parts):
            if node.tag != "li":
                node = self._open_html_tag(node, "li", li_attrs)
            self._add_html_text(node, part)
            if idx != len(parts) - 1:
                # close li by moving to parent
                node = node.parent or node

    def generate_html(self, root_node: Node, text: str) -> Node:
        active = root_node
        self.tag_is_open = not text.endswith("\n")

        active = self._open_alignment_tag(active)
        active = self._open_block_tag(active)
        active = self._open_indent_tag(active)

        if active.tag in {"ol", "ul", "li"}:
            self._add_list_text(active, text)
        else:
            self._add_html_text(active, text)
        return root_node


def build_attribute_run_list(attribute_runs: list[Any]) -> list[AttributeRunWrapper]:
    wrapped: list[AttributeRunWrapper] = []
    for run in attribute_runs:
        wrapped.append(AttributeRunWrapper(run=run))
    # condense similar attribute runs
    condensed: list[AttributeRunWrapper] = []
    idx = 0
    while idx < len(wrapped):
        current = wrapped[idx]
        length = current.run.length
        while idx + 1 < len(wrapped) and current.same_style(wrapped[idx + 1]):
            length += wrapped[idx + 1].run.length
            idx += 1
        current.run.length = length
        condensed.append(current)
        idx += 1

    for i, run in enumerate(condensed):
        if i > 0:
            run.previous_run = condensed[i - 1]
        if i < len(condensed) - 1:
            run.next_run = condensed[i + 1]
    return condensed


def htmlify_document(
    note_proto: Any, embedded_objects: list[Any], individual_files: bool = False
) -> Node:
    root = Node()
    # for NoteStoreProto, get document.note
    if hasattr(note_proto, "document"):
        note = note_proto.document.note
    else:
        note = note_proto.note
    note_text = note.note_text
    attribute_runs = build_attribute_run_list(list(note.attribute_run))
    embedded_index = 0
    current_index = 0

    for run in attribute_runs:
        if run.run.HasField("attachment_info"):
            if embedded_index < len(embedded_objects):
                root.add_child(embedded_objects[embedded_index].generate_html(individual_files))
            else:
                root.add_child("[Object missing, this is common for deleted notes]")
            embedded_index += 1
            current_index += run.run.length
            continue

        slice_to_add = note_text[current_index : current_index + run.run.length]
        # handle double-width chars
        double_characters = sum(1 for ch in slice_to_add if ord(ch) > 65535)
        if double_characters > 0:
            slice_to_add = note_text[
                current_index : current_index + run.run.length - double_characters
            ]
        run.generate_html(root, slice_to_add)
        current_index += run.run.length - double_characters

    return root
