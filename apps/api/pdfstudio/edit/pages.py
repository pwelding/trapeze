"""Page-level operations with pikepdf: rotate, delete, reorder, insert, extract, merge, split.

When pages leave the document, everything that pointed at them is cleaned up and reported:
bookmarks (their children move up a level), link annotations, named destinations and the
open action. Without this the removed pages would stay reachable and bloat the file.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

import pikepdf

from ..errors import ApiError
from ..settings import settings

ObjGen = tuple[int, int]


def check_pages(pdf: pikepdf.Pdf, pages: Iterable[int], what: str = "page") -> None:
    n = len(pdf.pages)
    bad = sorted({p for p in pages if p > n})
    if bad:
        raise ApiError(
            422,
            "page_out_of_range",
            f"{what.capitalize()} {', '.join(map(str, bad))} does not exist (document has {n})",
        )


def check_page_limit(pdf: pikepdf.Pdf) -> None:
    if len(pdf.pages) > settings.max_pages:
        raise ApiError(
            422,
            "too_many_pages",
            f"The result would have {len(pdf.pages)} pages; the limit is {settings.max_pages}",
        )


def rotate(pdf: pikepdf.Pdf, pages: list[int], degrees: int) -> None:
    check_pages(pdf, pages)
    for p in pages:
        pdf.pages[p - 1].rotate(degrees, relative=True)


def _dest_page(dest: Any, named: Callable[[Any], Any]) -> ObjGen | None:
    """The page objgen a destination points at, if any."""
    if isinstance(dest, (pikepdf.String, pikepdf.Name)):
        dest = named(dest)
    if isinstance(dest, pikepdf.Dictionary):
        dest = dest.get("/D")
    if isinstance(dest, pikepdf.Array) and len(dest) and isinstance(dest[0], pikepdf.Dictionary):
        return dest[0].objgen if dest[0].is_indirect else None
    return None


def _named_resolver(pdf: pikepdf.Pdf) -> Callable[[Any], Any]:
    tree = None
    names = pdf.Root.get("/Names")
    if isinstance(names, pikepdf.Dictionary) and "/Dests" in names:
        tree = pikepdf.NameTree(names.Dests)
    old = pdf.Root.get("/Dests")

    def resolve(name: Any) -> Any:
        key = str(name)
        if tree is not None and key in tree:
            return tree[key]
        if isinstance(old, pikepdf.Dictionary) and f"/{key.lstrip('/')}" in old:
            return old[f"/{key.lstrip('/')}"]
        return None

    return resolve


def _action_dest(obj: pikepdf.Dictionary) -> Any:
    if "/Dest" in obj:
        return obj.Dest
    action = obj.get("/A")
    if isinstance(action, pikepdf.Dictionary) and action.get("/S") == "/GoTo":
        return action.get("/D")
    return None


def prune_references(pdf: pikepdf.Pdf, removed: set[ObjGen], warnings: list[str]) -> None:
    if not removed:
        return
    named = _named_resolver(pdf)

    # Bookmarks: drop items for removed pages, keep their children.
    dropped = 0
    with pdf.open_outline() as outline:

        def clean(items: list[Any]) -> list[Any]:
            nonlocal dropped
            out: list[Any] = []
            for item in items:
                item.children[:] = clean(list(item.children))
                target = (
                    _dest_page(item.destination, named) if item.destination is not None else None
                )
                if target is None and item.action is not None:
                    target = _dest_page(item.action.get("/D"), named)
                if target in removed:
                    dropped += 1
                    out.extend(item.children)
                else:
                    out.append(item)
            return out

        outline.root[:] = clean(list(outline.root))
    if dropped:
        warnings.append(f"Removed {dropped} bookmark(s) that pointed to removed pages")

    links = 0
    for page in pdf.pages:
        annots = page.obj.get("/Annots")
        if not isinstance(annots, pikepdf.Array):
            continue
        keep = pikepdf.Array()
        for a in annots:
            if (
                isinstance(a, pikepdf.Dictionary)
                and a.get("/Subtype") == "/Link"
                and _dest_page(_action_dest(a), named) in removed
            ):
                links += 1
                continue
            keep.append(a)
        if len(keep) != len(annots):
            page.obj.Annots = keep
    if links:
        warnings.append(f"Removed {links} link(s) that pointed to removed pages")

    names = pdf.Root.get("/Names")
    if isinstance(names, pikepdf.Dictionary) and "/Dests" in names:
        tree = pikepdf.NameTree(names.Dests)
        for key in [k for k, v in tree.items() if _dest_page(v, named) in removed]:
            del tree[key]
    old = pdf.Root.get("/Dests")
    if isinstance(old, pikepdf.Dictionary):
        for key in [k for k, v in old.items() if _dest_page(v, named) in removed]:
            del old[key]
    if "/OpenAction" in pdf.Root:
        oa = pdf.Root.OpenAction
        target = _dest_page(oa if isinstance(oa, pikepdf.Array) else oa.get("/D"), named)
        if target in removed:
            del pdf.Root["/OpenAction"]

    acro = pdf.Root.get("/AcroForm")
    if isinstance(acro, pikepdf.Dictionary) and "/Fields" in acro:
        acro.Fields = pikepdf.Array(f for f in acro.Fields if not _field_only_on(f, removed))


def _field_only_on(field: Any, removed: set[ObjGen]) -> bool:
    """True if every widget of a form field sits on a removed page."""
    if not isinstance(field, pikepdf.Dictionary):
        return False
    kids = field.get("/Kids")
    widgets = list(kids) if isinstance(kids, pikepdf.Array) else [field]
    pages = [w.get("/P") for w in widgets if isinstance(w, pikepdf.Dictionary)]
    return bool(pages) and all(p is not None and p.objgen in removed for p in pages)


def set_pages(pdf: pikepdf.Pdf, order: list[int], warnings: list[str]) -> None:
    """Make the document's pages exactly `order` (1-based, unique); prune what is left out."""
    current = list(pdf.pages)
    keep = [current[i - 1] for i in order]
    kept = {p.obj.objgen for p in keep}
    removed = {p.obj.objgen for p in current} - kept
    del pdf.pages[:]
    for p in keep:
        pdf.pages.append(p)
    prune_references(pdf, removed, warnings)


def delete(pdf: pikepdf.Pdf, pages: list[int], warnings: list[str]) -> None:
    check_pages(pdf, pages)
    gone = set(pages)
    remaining = [i for i in range(1, len(pdf.pages) + 1) if i not in gone]
    if not remaining:
        raise ApiError(422, "invalid_operation", "A document must keep at least one page")
    set_pages(pdf, remaining, warnings)


def reorder(pdf: pikepdf.Pdf, order: list[int], warnings: list[str]) -> None:
    n = len(pdf.pages)
    if sorted(order) != list(range(1, n + 1)):
        raise ApiError(
            422,
            "invalid_operation",
            f"order must list every page 1..{n} exactly once (use delete_pages or extract_pages "
            "to drop pages)",
        )
    set_pages(pdf, order, warnings)


def extract(pdf: pikepdf.Pdf, pages: list[int], warnings: list[str]) -> None:
    check_pages(pdf, pages)
    set_pages(pdf, pages, warnings)


def _has_outline(pdf: pikepdf.Pdf) -> bool:
    outlines = pdf.Root.get("/Outlines")
    return isinstance(outlines, pikepdf.Dictionary) and "/First" in outlines


def _copy_in(target: pikepdf.Pdf, source: pikepdf.Pdf, pages: list[int], at: int) -> None:
    for offset, p in enumerate(pages):
        target.pages.insert(at + offset, source.pages[p - 1])


def insert(
    pdf: pikepdf.Pdf,
    at: int,
    source: pikepdf.Pdf | None,
    pages: list[int] | None,
    label: str,
    warnings: list[str],
) -> None:
    n = len(pdf.pages)
    if at > n + 1:
        raise ApiError(422, "page_out_of_range", f"at must be between 1 and {n + 1}")
    if source is None:
        count = 1 if pages is None else len(pages)
        ref = pdf.pages[min(at, n) - 1]
        mb = [float(v) for v in ref.mediabox]
        for i in range(count):
            pdf.pages.insert(
                at - 1 + i,
                pikepdf.Page(
                    pikepdf.Dictionary(
                        Type=pikepdf.Name.Page,
                        MediaBox=pikepdf.Array([0, 0, mb[2] - mb[0], mb[3] - mb[1]]),
                        Resources=pikepdf.Dictionary(),
                    )
                ),
            )
    else:
        wanted = pages or list(range(1, len(source.pages) + 1))
        check_pages(source, wanted, f"{label} page")
        _copy_in(pdf, source, wanted, at - 1)
        _foreign_warnings(source, label, warnings)
    check_page_limit(pdf)


def _foreign_warnings(source: pikepdf.Pdf, label: str, warnings: list[str]) -> None:
    if _has_outline(source):
        warnings.append(f"Bookmarks in {label} were not carried over")
    if "/AcroForm" in source.Root:
        warnings.append(f"Form fields in {label} are no longer fillable after combining files")


def merge(
    pdf: pikepdf.Pdf,
    sources: list[tuple[pikepdf.Pdf, str]],
    order: list[int] | None,
    warnings: list[str],
) -> None:
    parts = len(sources) + 1
    if order is None:
        order = list(range(parts))
    if sorted(order) != list(range(parts)):
        raise ApiError(
            422,
            "invalid_operation",
            f"order must list 0..{parts - 1} exactly once (0 is the document being edited)",
        )
    own = list(pdf.pages)
    del pdf.pages[:]
    for part in order:
        if part == 0:
            for p in own:
                pdf.pages.append(p)
        else:
            src, label = sources[part - 1]
            _copy_in(pdf, src, list(range(1, len(src.pages) + 1)), len(pdf.pages))
            _foreign_warnings(src, label, warnings)
    check_page_limit(pdf)


def parse_ranges(ranges: list[str], n: int) -> list[list[int]]:
    out: list[list[int]] = []
    for r in ranges:
        lo_s, _, hi_s = r.replace(" ", "").partition("-")
        lo, hi = int(lo_s), int(hi_s or lo_s)
        if lo < 1 or hi < lo or hi > n:
            raise ApiError(
                422, "page_out_of_range", f"Range '{r}' is not valid for a {n}-page document"
            )
        out.append(list(range(lo, hi + 1)))
    return out
