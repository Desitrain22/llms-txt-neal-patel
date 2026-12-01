"""What changed between two versions, at two levels: lines (for green/red display) and pages (for summaries).

Pure functions; the API and the HTML diff viewer both call these, so they can never disagree (D10).
"""
from difflib import SequenceMatcher

from app.models import Doc


def line_diff(old: str, new: str, context: int = 3) -> list[dict]:
    """Unified-diff hunks: [{old_start, new_start, lines: [{op: ' '|'+'|'-', text, old_no, new_no}]}].

    Unchanged stretches longer than 2×context are left out between hunks.
    """
    a, b = old.splitlines(), new.splitlines()
    hunks = []
    for group in SequenceMatcher(None, a, b, autojunk=False).get_grouped_opcodes(context):
        lines = []
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                lines += [{"op": " ", "text": a[i1 + k], "old_no": i1 + k + 1, "new_no": j1 + k + 1}
                          for k in range(i2 - i1)]
                continue
            if tag in ("replace", "delete"):
                lines += [{"op": "-", "text": a[i], "old_no": i + 1, "new_no": None} for i in range(i1, i2)]
            if tag in ("replace", "insert"):
                lines += [{"op": "+", "text": b[j], "old_no": None, "new_no": j + 1} for j in range(j1, j2)]
        hunks.append({"old_start": group[0][1] + 1, "new_start": group[0][3] + 1, "lines": lines})
    return hunks


def _index(doc: Doc | None) -> dict[str, tuple[str, dict]]:
    if doc is None:
        return {}
    return {item.url: (section.title, {"title": item.title, "description": item.description})
            for section in doc.sections for item in section.items}


def page_diff(old: Doc | None, new: Doc) -> list[dict]:
    """Per-page changes keyed by URL: added · removed · changed (title/description) · moved (section) · site."""
    before, after = _index(old), _index(new)
    changes = []
    if old is not None:
        for field in ("name", "summary"):
            if getattr(old, field) != getattr(new, field):
                changes.append({"change": "site", "field": field, "before": getattr(old, field),
                                "after": getattr(new, field)})
    for url, (section, item) in after.items():
        if url not in before:
            changes.append({"change": "added", "url": url, "section": section, "after": item})
            continue
        old_section, old_item = before[url]
        if old_section != section:
            changes.append({"change": "moved", "url": url, "section": section, "before": {**old_item, "section": old_section},
                            "after": {**item, "section": section}})
        elif old_item != item:
            changes.append({"change": "changed", "url": url, "section": section, "before": old_item, "after": item})
    for url, (section, item) in before.items():
        if url not in after:
            changes.append({"change": "removed", "url": url, "section": section, "before": item})
    return changes


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def summarize(changes: list[dict]) -> dict:
    """Counts plus a one-line changelog, e.g. '+2 pages · −1 page · 1 changed'."""
    added = sum(c["change"] == "added" for c in changes)
    removed = sum(c["change"] == "removed" for c in changes)
    changed = sum(c["change"] in ("changed", "moved", "site") for c in changes)
    parts = ([f"+{_plural(added, 'page')}"] if added else []) + ([f"−{_plural(removed, 'page')}"] if removed else [])
    parts += [f"{changed} changed"] if changed else []
    return {"added": added, "removed": removed, "changed": changed, "text": " · ".join(parts) or "no changes"}
