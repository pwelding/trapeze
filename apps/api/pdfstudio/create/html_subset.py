"""Parse untrusted HTML into a small, safe tree.

Only an allowlist of tags survives. Script-like elements are dropped with their content,
unknown tags are unwrapped (their text is kept), and every removal is reported as a
warning. Nothing is fetched: images must be inline data: URIs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser

BLOCK_TAGS = {
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "p",
    "ul",
    "ol",
    "li",
    "table",
    "thead",
    "tbody",
    "tfoot",
    "tr",
    "th",
    "td",
    "pre",
    "blockquote",
    "hr",
    "div",
    "img",
}
INLINE_TAGS = {"b", "strong", "i", "em", "u", "code", "a", "br", "span", "s", "del", "sub", "sup"}
DROP_WITH_CONTENT = {
    "script",
    "style",
    "iframe",
    "object",
    "embed",
    "noscript",
    "template",
    "svg",
    "math",
    "head",
    "title",
    "form",
    "input",
    "button",
    "select",
    "textarea",
    "video",
    "audio",
    "canvas",
}
VOID_TAGS = {"br", "hr", "img", "meta", "link", "input", "wbr", "col", "source", "area", "base"}
IGNORED_SILENTLY = {"html", "body", "meta", "link", "base", "wbr", "colgroup", "col"}
ALLOWED_ATTRS = {"img": {"src", "alt", "width", "height"}, "a": {"href"}}
SAFE_LINK_SCHEMES = ("http://", "https://", "mailto:")


@dataclass
class Node:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list[Node | str] = field(default_factory=list)


class _Builder(HTMLParser):
    def __init__(self, warnings: list[str]) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.stack: list[Node] = [self.root]
        self.drop_depth = 0
        self.warnings = warnings
        self._warned: set[str] = set()

    def _warn(self, key: str, message: str) -> None:
        if key not in self._warned:
            self._warned.add(key)
            self.warnings.append(message)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.drop_depth:
            if tag not in VOID_TAGS:
                self.drop_depth += 1
            return
        if tag in DROP_WITH_CONTENT:
            self._warn(f"drop:{tag}", f"Removed unsupported <{tag}> element and its content")
            if tag not in VOID_TAGS:
                self.drop_depth = 1
            return
        if tag not in BLOCK_TAGS | INLINE_TAGS:
            if tag not in IGNORED_SILENTLY:
                self._warn(f"unwrap:{tag}", f"Unsupported <{tag}> tag; kept its text only")
            return
        allowed = ALLOWED_ATTRS.get(tag, set())
        clean = {k: v for k, v in attrs if k in allowed and v is not None}
        dropped = [k for k, _ in attrs if k not in allowed]
        if any(k.startswith("on") for k in dropped):
            self._warn("attr:on", "Removed event-handler attributes")
        if (
            tag == "a"
            and "href" in clean
            and not clean["href"].lower().startswith(SAFE_LINK_SCHEMES)
        ):
            self._warn("href", "Removed links with unsupported URL schemes")
            del clean["href"]
        node = Node(tag, clean)
        self.stack[-1].children.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS and not self.drop_depth and self.stack[-1].tag == tag:
            self.stack.pop()
        elif tag not in VOID_TAGS and self.drop_depth:
            self.drop_depth -= 1

    def handle_endtag(self, tag: str) -> None:
        if self.drop_depth:
            if tag not in VOID_TAGS:
                self.drop_depth -= 1
            return
        # Close up to the matching open tag, tolerating sloppy nesting.
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data: str) -> None:
        if not self.drop_depth and data:
            self.stack[-1].children.append(data)

    def handle_comment(self, data: str) -> None:
        pass


def parse_html(source: str, warnings: list[str]) -> Node:
    builder = _Builder(warnings)
    builder.feed(source)
    builder.close()
    return builder.root
