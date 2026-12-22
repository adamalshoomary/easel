"""Q35 tests: each week note keeps its own name, and an edited note gets Canvas changes in the sections the student left alone.

    python -m unittest discover -s easel/tests -v
"""
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import test_easel as base     # sets EASEL_HOME to a temporary folder before it imports easel

easel = base.easel
ORIGIN = base.ORIGIN
W11 = "Week 11 - Application Programming Interfaces I.md"
W12 = "Week 12 - Application Programming Interface II.md"
W12_2 = "Week 12 - Application Programming Interface II (2).md"


def page(pid, title, slug, body, updated="2026-07-01T00:00:00Z"):
    return {"id": pid, "type": "Page", "title": title, "page_url": slug, "html_url": f"{ORIGIN}/courses/9/pages/{slug}",
            "body_md": body, "updated_at": updated}


def api_bundle(week11=True):
    """The IFB201 case of 2026-10-07: Week 11 and Week 12 have names that difflib rates 0.949 alike."""
    b = base.make_bundle()
    if week11:
        b["modules"].append({"id": 11, "name": "Week 11: Application Programming Interfaces I", "position": 11,
                             "items": [page(1101, "APIs part one", "apis-one", "REST basics.")]})
    b["modules"].append({"id": 12, "name": "Week 12 - Application Programming Interface II", "position": 12,
                         "items": [page(1201, "APIs part two", "apis-two", "GraphQL basics.")]})
    return b


def three_pages(a="Alpha text.", b="Beta text.", c="Gamma text.", name="Week 1: Basics"):
    """Week 01 with three pages, so the note has three `## ` sections."""
    bundle = base.make_bundle()
    bundle["modules"][0] = {"id": 1, "name": name, "position": 1, "items": [
        page(11, "Alpha", "alpha", a), page(12, "Beta", "beta", b), page(13, "Gamma", "gamma", c)]}
    return bundle


def section(text, heading):
    """The exact text of one section of a note, from its heading to the next `## ` heading."""
    start = text.index(heading + "\n")
    nxt = text.find("\n## ", start + 1)
    return text[start:nxt + 1] if nxt >= 0 else text[start:]


def add_my_notes(path, line, prop=None):
    text = path.read_text(encoding="utf-8")
    if prop:
        text = text.replace("updated:", prop + "\nupdated:", 1)
    path.write_text(text.rstrip("\n") + "\n\n" + line + "\n", encoding="utf-8")


class Q35(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="easel-q35-"))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(Path(base.TMP_HOME) / "bundles", ignore_errors=True)

    def T(self):
        return next(self.root.glob("ABC101*"))

    def manifest(self):
        return json.loads((self.T() / ".easel" / "manifest.json").read_text(encoding="utf-8"))

    def entry(self, key):
        return next(n for n in self.manifest()["notes"] if n["key"] == key)

    def set_manifest(self, change):
        p = self.T() / ".easel" / "manifest.json"
        m = json.loads(p.read_text(encoding="utf-8"))
        change(m)
        p.write_text(json.dumps(m, indent=1), encoding="utf-8")

    def refresh(self):
        return easel.refresh_units(["ABC101"], self.root)

    # ---- acceptance check 1
    def test_new_week_takes_its_own_name(self):
        base.run_unit(api_bundle(week11=False), self.root)
        weeks = self.T() / "3 Weeks"
        add_my_notes(weeks / W12, "Week 12 notes.")
        u = base.run_unit(api_bundle(), self.root)
        self.assertIn("REST basics.", (weeks / W11).read_text(encoding="utf-8"))
        w12 = (weeks / W12).read_text(encoding="utf-8")
        self.assertIn("GraphQL basics.", w12)
        self.assertIn("Week 12 notes.", w12)
        self.assertFalse((weeks / W12_2).exists())
        self.assertEqual(self.entry("Week 12")["path"], "3 Weeks/" + W12)
        self.assertEqual(self.entry("Week 11")["path"], "3 Weeks/" + W11)
        self.assertEqual(u.checks["links_bad"], 0)

    # ---- acceptance check 2
    def test_swapped_weeks_heal_at_refresh(self):
        base.run_unit(api_bundle(), self.root, cache=True)
        weeks = self.T() / "3 Weeks"
        # The state that 2026-10-07 left: Week 11 in the Week 12 file, Week 12 in "(2)".
        (weeks / W12).rename(weeks / W12_2)
        (weeks / W11).rename(weeks / W12)
        add_my_notes(weeks / W12, "REST notes.", "tags: [w11]")
        add_my_notes(weeks / W12_2, "GraphQL notes.", "tags: [w12]")

        def bug(m):
            for n in m["notes"]:
                if n["key"] == "Week 11":
                    n["path"] = "3 Weeks/" + W12
                elif n["key"] == "Week 12":
                    n["path"] = "3 Weeks/" + W12_2
        self.set_manifest(bug)
        self.refresh()
        w11, w12 = (weeks / W11).read_text(encoding="utf-8"), (weeks / W12).read_text(encoding="utf-8")
        self.assertIn("REST basics.", w11)
        self.assertIn("REST notes.", w11)
        self.assertIn("tags: [w11]", w11)
        self.assertIn("GraphQL basics.", w12)
        self.assertIn("GraphQL notes.", w12)
        self.assertIn("tags: [w12]", w12)
        self.assertFalse((weeks / W12_2).exists())
        self.assertEqual(self.entry("Week 11")["path"], "3 Weeks/" + W11)
        self.assertEqual(self.entry("Week 12")["path"], "3 Weeks/" + W12)
        report = (self.T() / ".easel" / "report.txt").read_text(encoding="utf-8")
        self.assertIn("notes renamed:", report)
        self.assertIn(" ok / 0 broken", report)
        # The next run changes nothing.
        before = {p.name: p.read_bytes() for p in weeks.glob("*.md")}
        self.refresh()
        self.assertEqual({p.name: p.read_bytes() for p in weeks.glob("*.md")}, before)

    # ---- acceptance check 3
    def test_two_notes_swap_names(self):
        base.run_unit(base.make_bundle(), self.root)
        weeks = self.T() / "3 Weeks"
        one, two = weeks / "Week 01 - Basics.md", weeks / "Week 02 - More.md"
        add_my_notes(one, "Notes for week one.")
        add_my_notes(two, "Notes for week two.")
        tmp = weeks / "swap.tmp"
        one.rename(tmp)
        two.rename(one)
        tmp.rename(two)

        def swap(m):
            for n in m["notes"]:
                if n["key"] == "Week 01":
                    n["path"] = "3 Weeks/" + two.name
                elif n["key"] == "Week 02":
                    n["path"] = "3 Weeks/" + one.name
        self.set_manifest(swap)
        u = base.run_unit(base.make_bundle(), self.root)
        self.assertIn("Notes for week one.", one.read_text(encoding="utf-8"))
        self.assertIn("Hello.", one.read_text(encoding="utf-8"))
        self.assertIn("Notes for week two.", two.read_text(encoding="utf-8"))
        self.assertIn("A Canvas page called My notes.", two.read_text(encoding="utf-8"))
        self.assertEqual(sorted(p.name for p in weeks.iterdir()), [one.name, two.name])
        self.assertEqual(u.result["renamed"], 2)
        self.assertEqual(self.entry("Week 01")["path"], "3 Weeks/" + one.name)

    # ---- acceptance check 4
    def test_renamed_edited_note_stays_edited(self):
        base.run_unit(api_bundle(), self.root, cache=True)
        weeks = self.T() / "3 Weeks"
        (weeks / W12).rename(weeks / W12_2)
        (weeks / W11).rename(weeks / W12)
        # Week 11 has a section the student changed. Week 12 was edited before Q35: no section record.
        w11 = (weeks / W12).read_text(encoding="utf-8").replace("REST basics.", "REST basics. Exam: know the verbs.")
        (weeks / W12).write_text(w11, encoding="utf-8")
        w12 = (weeks / W12_2).read_text(encoding="utf-8").replace("GraphQL basics.", "GraphQL, as the tutor said.")
        (weeks / W12_2).write_text(w12, encoding="utf-8")
        old = {}

        def bug(m):
            for n in m["notes"]:
                if n["key"] == "Week 11":
                    n["path"], n["edited"] = "3 Weeks/" + W12, True
                elif n["key"] == "Week 12":
                    n["path"], n["edited"] = "3 Weeks/" + W12_2, True
                    n.pop("parts")
                    old["sha"] = n["sha"]
        self.set_manifest(bug)
        self.refresh()
        self.assertEqual((weeks / W11).read_text(encoding="utf-8"), w11)
        self.assertEqual((weeks / W12).read_text(encoding="utf-8"), w12)
        e11, e12 = self.entry("Week 11"), self.entry("Week 12")
        self.assertEqual((e11["path"], e11.get("edited")), ("3 Weeks/" + W11, True))
        self.assertTrue(e11.get("parts"))
        self.assertEqual((e12["path"], e12.get("edited"), e12["sha"]), ("3 Weeks/" + W12, True, old["sha"]))
        self.assertNotIn("parts", e12)

    # ---- acceptance check 5
    def test_sections_update_around_an_edit(self):
        base.run_unit(three_pages(), self.root)
        note = self.T() / "3 Weeks" / "Week 01 - Basics.md"
        text = note.read_text(encoding="utf-8")
        text = text.replace("# Week 01 - Basics\n", "# Week 01 - Basics\n\nRead before the tutorial.\n", 1)
        text = text.replace("Beta text.", "Beta text.\n\n> [!warning] Gen AI\n> Allowed in A2 (email from the coordinator).")
        text = text.replace("updated:", "tags: [exam]\nupdated:", 1)
        note.write_text(text, encoding="utf-8")
        mine_top, mine_beta = text[text.index("# Week 01"):text.index("## Alpha")], section(text, "## Beta")
        u = base.run_unit(three_pages(a="Alpha changed on Canvas.", b="Beta changed on Canvas."), self.root)
        out = note.read_text(encoding="utf-8")
        self.assertIn("Alpha changed on Canvas.", out)
        self.assertNotIn("Beta changed on Canvas.", out)
        self.assertEqual(section(out, "## Beta"), mine_beta)
        self.assertIn(mine_top, out)
        self.assertIn("tags: [exam]", out)
        self.assertIn(note.name, u.result["edited"])
        self.assertEqual(u.result["clash"], {note.name: ["Beta"]})
        report = (self.T() / ".easel" / "report.txt").read_text(encoding="utf-8")
        self.assertIn("sections you edited that also changed on Canvas", report)
        self.assertIn(f"  {note.name}: Beta", report)
        self.assertNotIn("edit", u.summary.lower())
        # The next run with the same Canvas data changes nothing and names no section.
        u = base.run_unit(three_pages(a="Alpha changed on Canvas.", b="Beta changed on Canvas."), self.root)
        self.assertEqual(note.read_text(encoding="utf-8"), out)
        self.assertEqual(u.result["clash"], {})
        self.assertTrue(self.entry("Week 01").get("edited"))

    def test_edit_before_the_first_heading_counts(self):
        base.run_unit(three_pages(), self.root)
        note = self.T() / "3 Weeks" / "Week 01 - Basics.md"
        text = note.read_text(encoding="utf-8").replace("# Week 01 - Basics\n", "# Week 01 - Basics\n\nMy summary of the week.\n", 1)
        note.write_text(text, encoding="utf-8")
        u = base.run_unit(three_pages(c="Gamma changed on Canvas.", name="Week 1: Basics renamed"), self.root)
        out = note.read_text(encoding="utf-8")
        self.assertIn("# Week 01 - Basics\n\nMy summary of the week.\n", out)
        self.assertNotIn("# Week 01 - Basics renamed", out)
        self.assertIn("Gamma changed on Canvas.", out)
        self.assertEqual(u.result["clash"], {note.name: ["the text before the first heading"]})

    def test_removed_and_added_sections(self):
        base.run_unit(three_pages(), self.root)
        note = self.T() / "3 Weeks" / "Week 01 - Basics.md"
        text = note.read_text(encoding="utf-8")
        text = text.replace(section(text, "## Gamma"), "").replace("Alpha text.", "Alpha text.\n\n## My own heading\n\nMy own text.")
        note.write_text(text, encoding="utf-8")
        b = three_pages(b="Beta changed on Canvas.")
        b["modules"][0]["items"].append(page(14, "Delta", "delta", "Delta is new."))
        base.run_unit(b, self.root)
        out = note.read_text(encoding="utf-8")
        self.assertNotIn("Gamma text.", out)
        self.assertIn("Beta changed on Canvas.", out)
        self.assertIn("Delta is new.", out)
        self.assertIn("## My own heading\n\nMy own text.\n", out)
        self.assertLess(out.index("## My own heading"), out.index("## Beta"))

    def test_a_property_never_freezes_a_section(self):
        base.run_unit(three_pages(), self.root)
        note = self.T() / "3 Weeks" / "Week 01 - Basics.md"
        note.write_text(note.read_text(encoding="utf-8").replace("updated:", "status_mine: reading\nupdated:", 1), encoding="utf-8")
        u = base.run_unit(three_pages(a="Alpha changed on Canvas.", b="Beta changed on Canvas."), self.root)
        out = note.read_text(encoding="utf-8")
        self.assertIn("Alpha changed on Canvas.", out)
        self.assertIn("Beta changed on Canvas.", out)
        self.assertIn("status_mine: reading", out)
        self.assertNotIn(note.name, u.result["edited"])
        self.assertEqual(u.result["clash"], {})

    # ---- acceptance check 6
    def test_note_edited_before_q35_stays_whole(self):
        base.run_unit(three_pages(), self.root)
        note = self.T() / "3 Weeks" / "Week 01 - Basics.md"
        edited = note.read_text(encoding="utf-8").replace("Beta text.", "Beta text, with my correction.")
        note.write_text(edited, encoding="utf-8")

        def before_q35(m):
            for n in m["notes"]:
                n.pop("parts", None)
                if n["key"] == "Week 01":
                    n["edited"] = True
        self.set_manifest(before_q35)
        u = base.run_unit(three_pages(a="Alpha changed on Canvas."), self.root)
        self.assertEqual(note.read_text(encoding="utf-8"), edited)
        self.assertEqual(u.result["whole"], {note.name: ["Alpha", "Beta"]})
        report = (self.T() / ".easel" / "report.txt").read_text(encoding="utf-8")
        self.assertIn("kept whole as you edited them", report)
        self.assertIn(f"  {note.name} differs from Canvas in: Alpha; Beta", report)
        self.assertNotIn("parts", self.entry("Week 01"))
        # --reset-edited writes the Canvas version and starts the section record.
        base.run_unit(three_pages(a="Alpha changed on Canvas."), self.root, reset_edited=True)
        self.assertIn("Beta text.", note.read_text(encoding="utf-8"))
        self.assertTrue(self.entry("Week 01").get("parts"))
        self.assertFalse(self.entry("Week 01").get("edited"))


    # ---- 5.1.0: link paths that Obsidian rewrote, and easel's own relative dates, are no edit
    def test_rewritten_links_are_no_edit(self):
        bundle = base.make_bundle()
        base.run_unit(bundle, self.root)
        note = next((self.T() / "3 Weeks").glob("Week 01*.md"))
        first = note.read_text(encoding="utf-8")
        self.assertRegex(first, r"\]\(\.\./Files/[^)]+\)")
        # Obsidian moved the folder and wrote each link as the bare file name, on 2026-10-28.
        moved = re.sub(r"\]\(\.\./Files/(?:[^)/]+/)*([^)/]+)\)", r"](\1)", first)
        self.assertNotEqual(moved, first)
        note.write_text(moved, encoding="utf-8")

        def before_q35(m):
            for n in m["notes"]:
                n.pop("parts", None)
                if n["path"] == "3 Weeks/" + note.name:
                    n["edited"] = True
        self.set_manifest(before_q35)
        u = base.run_unit(bundle, self.root)
        self.assertEqual(note.read_text(encoding="utf-8"), first)
        self.assertNotIn(note.name, u.result.get("whole", {}))
        self.assertNotIn(note.name, u.result["edited"])
        self.assertTrue(self.entry("Week 01").get("parts"))
        # With a section record, a rewrite of the links later is no edit either.
        note.write_text(moved, encoding="utf-8")
        u = base.run_unit(bundle, self.root)
        self.assertEqual(note.read_text(encoding="utf-8"), first)
        self.assertNotIn(note.name, u.result["edited"])

    def test_a_real_edit_beside_rewritten_links_stays(self):
        bundle = base.make_bundle()
        base.run_unit(bundle, self.root)
        note = next((self.T() / "3 Weeks").glob("Week 01*.md"))
        moved = re.sub(r"\]\(\.\./Files/(?:[^)/]+/)*([^)/]+)\)", r"](\1)", note.read_text(encoding="utf-8"))
        mine = moved.replace("Hello.", "Hello. My tutor says this is examinable.", 1)
        self.assertNotEqual(mine, moved)
        note.write_text(mine, encoding="utf-8")

        def before_q35(m):
            for n in m["notes"]:
                n.pop("parts", None)
        self.set_manifest(before_q35)
        u = base.run_unit(bundle, self.root)
        self.assertEqual(note.read_text(encoding="utf-8"), mine)
        self.assertIn(note.name, u.result["whole"])

    def test_relative_dates_and_link_forms_compare_alike(self):
        a = "> [!info] Due Fri 23 Oct 2026, 23:59 (5 days ago) · 30 points\n[L](IFB201%20Lecture%201%20(Intro%20V6.1-1.pdf)\n"
        b = "> [!info] Due Fri 23 Oct 2026, 23:59 (13 days ago) · 30 points\n[L](<../Files/Week 01/IFB201 Lecture 1 (Intro V6.1-1.pdf>)\n"
        self.assertEqual(easel.edit_norm(a), easel.edit_norm(b))
        self.assertEqual(easel.sec_sha(a), easel.sec_sha(b))
        self.assertNotEqual(easel.edit_norm("[L](a/one.pdf)"), easel.edit_norm("[L](a/two.pdf)"))
        self.assertNotEqual(easel.edit_norm("I met them 3 days ago."), easel.edit_norm("I met them 4 days ago."))
        self.assertEqual(easel.link_norm("[x](https://example.com/a_(b))"), "[x](https://example.com/a_(b))")
        self.assertEqual(easel.link_norm("|[a](x/b.pdf)|[c](y/d.pdf)|"), "|[a](b.pdf)|[c](d.pdf)|")


class Sections(unittest.TestCase):
    def test_split_gives_the_text_back(self):
        text = "# T\n\nlead\n\n## A\none\n\n```\n## not a heading\n```\n\n## B\ntwo\n\n## A\nthree\n"
        parts = easel.note_sections(text)
        self.assertEqual("".join(t for _, t in parts), text)
        self.assertEqual([k for k, _ in parts], ["", "## A", "## B", "## A\x002"])

    def test_merge_without_edits_is_the_canvas_text(self):
        old = "# T\n\n## A\none\n\n## B\ntwo\n"
        new = "# T\n\n## A\none, new\n\n## B\ntwo\n"
        self.assertEqual(easel.merge_sections("\n" + old + "\n", easel.section_record(old), new), (new, [], []))


if __name__ == "__main__":
    unittest.main()
