from app.diff import line_diff, page_diff, summarize
from app.models import Doc, Item, Section


def doc(sections, name="Acme", summary="Payments."):
    return Doc(name=name, summary=summary, sections=[Section(t, [Item(u, ti, d) for u, ti, d in items])
                                                     for t, items in sections])


def test_line_diff_marks_added_removed_with_line_numbers():
    old = "# A\n\n## S\n\n- [x](https://a.test/x): old\n"
    new = "# A\n\n## S\n\n- [x](https://a.test/x): new\n- [y](https://a.test/y): added\n"
    hunks = line_diff(old, new)
    assert len(hunks) == 1
    lines = hunks[0]["lines"]
    removed = [ln for ln in lines if ln["op"] == "-"]
    added = [ln for ln in lines if ln["op"] == "+"]
    assert removed == [{"op": "-", "text": "- [x](https://a.test/x): old", "old_no": 5, "new_no": None}]
    assert [ln["text"] for ln in added] == ["- [x](https://a.test/x): new", "- [y](https://a.test/y): added"]
    assert added[0]["new_no"] == 5 and added[0]["old_no"] is None
    assert all(ln["old_no"] and ln["new_no"] for ln in lines if ln["op"] == " ")


def test_line_diff_collapses_context():
    old = "\n".join(f"line {i}" for i in range(40))
    new = old.replace("line 5", "line five").replace("line 35", "line thirty-five")
    hunks = line_diff(old, new, context=2)
    assert len(hunks) == 2  # the 28 unchanged lines between the edits are collapsed
    assert hunks[1]["old_start"] == 34 and len(hunks[0]["lines"]) == 6


def test_line_diff_identical_is_empty():
    assert line_diff("a\nb\n", "a\nb\n") == []


def test_page_diff_added_removed_changed_moved():
    old = doc([("Get started", [("https://a.test/pricing", "Pricing", "Plans."), ("https://a.test/demo", "Demo", "")]),
               ("Company", [("https://a.test/careers", "Careers", "Jobs.")])])
    new = doc([("Get started", [("https://a.test/pricing", "Pricing", "Plans and fees."),
                                ("https://a.test/signup", "Sign up", "Create an account.")]),
               ("Product", [("https://a.test/demo", "Demo", "")])], summary="Payments for everyone.")
    changes = {(c["change"], c.get("url")) for c in page_diff(old, new)}
    assert ("added", "https://a.test/signup") in changes
    assert ("removed", "https://a.test/careers") in changes
    assert ("changed", "https://a.test/pricing") in changes
    assert ("moved", "https://a.test/demo") in changes
    assert ("site", None) in changes
    pricing = next(c for c in page_diff(old, new) if c.get("url") == "https://a.test/pricing")
    assert pricing["before"]["description"] == "Plans." and pricing["after"]["description"] == "Plans and fees."


def test_page_diff_against_nothing_is_all_added():
    new = doc([("Get started", [("https://a.test/pricing", "Pricing", "")])])
    assert [c["change"] for c in page_diff(None, new)] == ["added"]


def test_summarize_text():
    changes = [{"change": "added"}, {"change": "added"}, {"change": "removed"}, {"change": "changed"}]
    s = summarize(changes)
    assert s == {"added": 2, "removed": 1, "changed": 1, "text": "+2 pages · −1 page · 1 changed"}
    assert summarize([])["text"] == "no changes"
    assert summarize([{"change": "moved"}, {"change": "site"}])["changed"] == 2
