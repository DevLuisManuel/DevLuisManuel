"""Tests for scripts/sync_cv.py. Run with: python3 -m unittest discover -s tests"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import sync_cv


def role(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "start": "2022-06",
        "end": "2024-03",
        "title": "Technical lead",
        "domain": "Enterprise web platforms",
        "summary": "Led a backend team of four.",
        "stack": ["Laravel", "MySQL"],
    }
    base.update(overrides)
    return base


def cv_payload(*roles: dict[str, object], years: int = 10) -> dict[str, object]:
    return {
        "version": 1,
        "yearsOfExperience": years,
        "careerStart": "2016-04",
        "roles": list(roles),
    }


README = "intro\n<!-- cv:experience:start -->\nold\n<!-- cv:experience:end -->\noutro\n"


class ParseCvTest(unittest.TestCase):
    def test_keeps_only_known_fields_so_unexpected_data_is_never_rendered(self) -> None:
        cv = sync_cv.parse_cv(cv_payload(role(company="Acme Corp")))
        rendered = sync_cv.render_experience(cv)
        self.assertNotIn("Acme", rendered)
        self.assertIn("Technical lead", rendered)

    def test_rejects_an_unsupported_version(self) -> None:
        with self.assertRaises(ValueError):
            sync_cv.parse_cv({**cv_payload(role()), "version": 2})

    def test_rejects_a_role_with_a_missing_field(self) -> None:
        broken = role()
        del broken["end"]
        with self.assertRaises(ValueError):
            sync_cv.parse_cv(cv_payload(broken))


class RenderExperienceTest(unittest.TestCase):
    def test_lists_roles_newest_first_with_their_period(self) -> None:
        cv = sync_cv.parse_cv(
            cv_payload(
                role(start="2018-01", end="2021-05", title="Older"),
                role(start="2025-02", end="2025-07", title="Newer"),
            )
        )
        rendered = sync_cv.render_experience(cv)
        self.assertLess(rendered.index("Newer"), rendered.index("Older"))
        self.assertIn("| 2025 | **Newer** |", rendered)
        self.assertIn("| 2018–2021 | **Older** |", rendered)

    def test_states_the_years_of_experience(self) -> None:
        rendered = sync_cv.render_experience(
            sync_cv.parse_cv(cv_payload(role(), years=11))
        )
        self.assertIn("11 years", rendered)

    def test_escapes_pipes_so_the_table_cannot_break(self) -> None:
        cv = sync_cv.parse_cv(cv_payload(role(summary="Reads | writes")))
        self.assertIn("Reads \\| writes", sync_cv.render_experience(cv))


class ReplaceBlockTest(unittest.TestCase):
    def test_replaces_only_the_text_between_the_markers(self) -> None:
        updated = sync_cv.replace_block(README, "new")
        self.assertEqual(
            updated,
            "intro\n<!-- cv:experience:start -->\nnew\n<!-- cv:experience:end -->\noutro\n",
        )

    def test_rejects_a_readme_without_markers(self) -> None:
        with self.assertRaises(ValueError):
            sync_cv.replace_block("no markers here\n", "new")


class MainTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.readme = self.tmp / "README.md"
        self.readme.write_text(README, encoding="utf-8")
        self.source = self.tmp / "cv.json"
        self.source.write_text(json.dumps(cv_payload(role())), encoding="utf-8")

    def run_main(self, *args: str) -> int:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return sync_cv.main(
                [*args, "--source", str(self.source), "--readme", str(self.readme)]
            )

    def test_writes_the_generated_block_into_the_readme(self) -> None:
        self.assertEqual(self.run_main(), 0)
        self.assertIn("**Technical lead**", self.readme.read_text(encoding="utf-8"))

    def test_check_mode_reports_an_outdated_readme_without_writing(self) -> None:
        self.assertEqual(self.run_main("--check"), 1)
        self.assertEqual(self.readme.read_text(encoding="utf-8"), README)

    def test_check_mode_passes_once_the_readme_is_current(self) -> None:
        self.run_main()
        self.assertEqual(self.run_main("--check"), 0)


if __name__ == "__main__":
    unittest.main()
