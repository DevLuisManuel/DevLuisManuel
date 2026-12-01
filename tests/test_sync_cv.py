"""Tests for scripts/sync_cv.py. Run with: .venv/bin/python -m unittest discover -s tests"""

from __future__ import annotations

import http.client
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import TYPE_CHECKING
from unittest import mock

if TYPE_CHECKING:
    from typing import Self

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


class FakeResponse:
    """Stands in for urlopen's response; a body of None drops the connection mid-read."""

    def __init__(self, body: bytes | None) -> None:
        self.body = body

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None

    def read(self) -> bytes:
        if self.body is None:
            raise http.client.IncompleteRead(b"{")
        return self.body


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

    def test_rejects_a_role_that_is_not_an_object(self) -> None:
        with self.assertRaises(TypeError):
            sync_cv.parse_cv({**cv_payload(role()), "roles": ["Technical lead"]})

    def test_rejects_a_stack_that_is_not_a_list_of_strings(self) -> None:
        for stack in ("Laravel", ["Laravel", 8]):
            with self.subTest(stack=stack), self.assertRaises(ValueError):
                sync_cv.parse_cv(cv_payload(role(stack=stack)))

    def test_rejects_years_of_experience_that_are_boolean_or_negative(self) -> None:
        for years in (True, -1):
            with self.subTest(years=years), self.assertRaises(ValueError):
                sync_cv.parse_cv({**cv_payload(role()), "yearsOfExperience": years})

    def test_rejects_role_periods_that_are_not_year_and_month(self) -> None:
        for field, value in (
            ("end", "present"),
            ("start", "06/2022"),
            ("start", "2022-13"),
            ("end", "2024"),
        ):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                sync_cv.parse_cv(cv_payload(role(**{field: value})))

    def test_rejects_a_career_start_that_is_not_year_and_month(self) -> None:
        with self.assertRaises(ValueError):
            sync_cv.parse_cv({**cv_payload(role()), "careerStart": "April 2016"})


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

    def test_escapes_markup_so_the_cv_cannot_add_links_or_html(self) -> None:
        summary = "See [site](https://example.com) <img src=x> & more"
        rendered = sync_cv.render_experience(
            sync_cv.parse_cv(cv_payload(role(summary=summary)))
        )
        self.assertIn(
            "See \\[site\\](https://example.com) &lt;img src=x&gt; &amp; more", rendered
        )
        self.assertNotIn("<img", rendered)

    def test_escapes_emphasis_code_and_backslashes_too(self) -> None:
        summary = r"*bold* _it_ `code` back\slash \| pipe"
        rendered = sync_cv.render_experience(
            sync_cv.parse_cv(cv_payload(role(summary=summary)))
        )
        self.assertIn(r"\*bold\* \_it\_ \`code\` back\\slash \\\| pipe", rendered)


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
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.tmp = Path(workspace.name)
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

    def run_fetching(self, response: FakeResponse) -> int:
        with (
            mock.patch.object(sync_cv.urllib.request, "urlopen", return_value=response),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            return sync_cv.main(["--readme", str(self.readme)])

    def test_fetches_the_published_cv_when_no_source_is_given(self) -> None:
        body = json.dumps(cv_payload(role())).encode("utf-8")
        self.assertEqual(self.run_fetching(FakeResponse(body)), 0)
        self.assertIn("**Technical lead**", self.readme.read_text(encoding="utf-8"))

    def test_reports_a_dropped_connection_as_an_error_not_as_drift(self) -> None:
        self.assertEqual(self.run_fetching(FakeResponse(None)), 2)
        self.assertEqual(self.readme.read_text(encoding="utf-8"), README)

    def test_reports_unreadable_input_as_an_error(self) -> None:
        cases = {
            "malformed JSON": lambda: self.source.write_text(
                "{not json", encoding="utf-8"
            ),
            "missing source": lambda: self.source.unlink(),
            "README without markers": lambda: self.readme.write_text(
                "no markers\n", encoding="utf-8"
            ),
        }
        for name, break_input in cases.items():
            with self.subTest(name):
                self.setUp()
                break_input()
                self.assertEqual(self.run_main(), 2)

    def test_a_failed_write_leaves_the_readme_intact(self) -> None:
        with mock.patch.object(sync_cv.os, "replace", side_effect=OSError("disk full")):
            self.assertEqual(self.run_main(), 2)
        self.assertEqual(self.readme.read_text(encoding="utf-8"), README)
        left = sorted(path.name for path in self.tmp.iterdir())
        self.assertEqual(left, ["README.md", "cv.json"])

    def test_updates_a_symlinked_readme_through_its_target(self) -> None:
        target = self.tmp / "README.real.md"
        self.readme.rename(target)
        self.readme.symlink_to(target)
        self.assertEqual(self.run_main(), 0)
        self.assertTrue(self.readme.is_symlink())
        self.assertIn("**Technical lead**", target.read_text(encoding="utf-8"))

    def test_flushes_the_new_readme_to_disk_before_swapping_it_in(self) -> None:
        calls: list[str] = []
        real_fsync, real_replace = os.fsync, os.replace

        def fsync(descriptor: int) -> None:
            calls.append("fsync")
            real_fsync(descriptor)

        def replace(source: str, destination: Path) -> None:
            calls.append("replace")
            real_replace(source, destination)

        with (
            mock.patch.object(sync_cv.os, "fsync", side_effect=fsync),
            mock.patch.object(sync_cv.os, "replace", side_effect=replace),
        ):
            self.assertEqual(self.run_main(), 0)
        self.assertEqual(calls, ["fsync", "replace"])

    def test_keeps_the_readme_permissions(self) -> None:
        self.readme.chmod(0o640)
        self.run_main()
        self.assertEqual(self.readme.stat().st_mode & 0o777, 0o640)


if __name__ == "__main__":
    unittest.main()
