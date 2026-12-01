#!/usr/bin/env python3
"""Regenerates the experience block of README.md from the site's /cv.json.

The site (https://devluismanuel.github.io) holds the single source of truth for the CV.
This script copies its roles into README.md, between the markers
`<!-- cv:experience:start -->` and `<!-- cv:experience:end -->`.

Only the fields this script knows are rendered, so anything unexpected in the JSON
(an employer name, for example) can never reach the README. Markup inside those fields
is escaped, and periods must be YYYY-MM.

Usage:
    python3 scripts/sync_cv.py                   # fetch the published /cv.json
    python3 scripts/sync_cv.py --source cv.json  # use a local copy instead
    python3 scripts/sync_cv.py --check           # exit 1 when README.md is out of date

Exits 2, without touching README.md, when the CV cannot be read or the README cannot
be written.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

CV_URL = "https://devluismanuel.github.io/cv.json"
START = "<!-- cv:experience:start -->"
END = "<!-- cv:experience:end -->"
README = Path(__file__).resolve().parent.parent / "README.md"
TEXT_FIELDS = ("title", "domain", "summary")
YEAR_MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
# Markdown and HTML would read these as markup; a table cell shows them as text.
MARKUP = str.maketrans(
    {
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        "\\": "\\\\",
        "[": "\\[",
        "]": "\\]",
        "|": "\\|",
        "*": "\\*",
        "_": "\\_",
        "`": "\\`",
    }
)


@dataclass(frozen=True)
class Role:
    start: str
    end: str
    title: str
    domain: str
    summary: str
    stack: tuple[str, ...]


@dataclass(frozen=True)
class Cv:
    years_of_experience: int
    career_start: str
    roles: tuple[Role, ...]


def _text(record: dict[str, object], field: str) -> str:
    value = record.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected a non-empty string for '{field}'")
    return value.strip()


def _year_month(record: dict[str, object], field: str) -> str:
    value = _text(record, field)
    if not YEAR_MONTH.fullmatch(value):
        raise ValueError(f"Expected '{field}' as YYYY-MM, got {value!r}")
    return value


def _role(record: object) -> Role:
    if not isinstance(record, dict):
        raise TypeError("Each role must be an object")
    stack = record.get("stack")
    if not isinstance(stack, list) or not all(isinstance(item, str) for item in stack):
        raise ValueError("Expected 'stack' to be a list of strings")
    start, end = _year_month(record, "start"), _year_month(record, "end")
    title, domain, summary = (_text(record, field) for field in TEXT_FIELDS)
    return Role(start, end, title, domain, summary, tuple(stack))


def parse_cv(payload: object) -> Cv:
    """Validates /cv.json version 1 and keeps only the fields the README renders."""
    if not isinstance(payload, dict) or payload.get("version") != 1:
        raise ValueError("Unsupported /cv.json: expected an object with version 1")
    years = payload.get("yearsOfExperience")
    roles = payload.get("roles")
    if not isinstance(years, int) or isinstance(years, bool) or years < 0:
        raise ValueError("Expected 'yearsOfExperience' to be a non-negative integer")
    if not isinstance(roles, list) or not roles:
        raise ValueError("Expected 'roles' to be a non-empty list")
    return Cv(
        years,
        _year_month(payload, "careerStart"),
        tuple(_role(item) for item in roles),
    )


def _cell(value: str) -> str:
    """Flattens whitespace and escapes markup, so a cell can only ever show text."""
    return " ".join(value.split()).translate(MARKUP)


def _period(role: Role) -> str:
    first, last = role.start[:4], role.end[:4]
    return first if first == last else f"{first}–{last}"


def render_experience(cv: Cv) -> str:
    rows = [
        f"| {_period(role)} | **{_cell(role.title)}** | {_cell(role.domain)} | {_cell(role.summary)} |"
        for role in sorted(cv.roles, key=lambda role: role.start, reverse=True)
    ]
    return "\n".join(
        [
            (
                f"{cv.years_of_experience} years of production backend work since "
                f"{cv.career_start[:4]}. Employer and client names are shared on request."
            ),
            "",
            "| When | Role | Domain | What I did |",
            "|------|------|--------|------------|",
            *rows,
        ]
    )


def replace_block(readme: str, block: str) -> str:
    start = readme.find(START)
    end = readme.find(END)
    if start == -1 or end == -1 or end < start:
        raise ValueError(
            f"README.md needs the markers {START} and {END}, in that order"
        )
    return f"{readme[: start + len(START)]}\n{block}\n{readme[end:]}"


def _load(source: str | None) -> object:
    if source is not None:
        return json.loads(Path(source).read_text(encoding="utf-8"))
    request = urllib.request.Request(
        CV_URL, headers={"User-Agent": "profile-readme-sync"}
    )
    with urllib.request.urlopen(
        request, timeout=10
    ) as response:  # fixed https URL, never user input
        return json.loads(response.read().decode("utf-8"))


def _write_atomically(path: Path, text: str) -> None:
    """Writes beside the file, syncs it to disk, then swaps it in.

    An interrupted run or a power loss never leaves a truncated README: it holds either
    the old text or the new one (the directory is not fsynced, so a crash right after
    the swap may keep the old text). A symlinked
    README is updated through its target. The directory must be writable; the mode
    bits carry over, ownership does not (the script runs as the file's owner).
    """
    target = path.resolve()
    descriptor, temporary = tempfile.mkstemp(
        dir=target.parent, prefix=f".{target.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, target.stat().st_mode & 0o777)
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _fail(error: Exception) -> int:
    print(f"sync_cv: {error}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sync the README experience block from /cv.json."
    )
    parser.add_argument(
        "--source", help="Read a local cv.json instead of the published one."
    )
    parser.add_argument("--readme", default=str(README), help="README file to update.")
    parser.add_argument(
        "--check", action="store_true", help="Exit 1 if the README is out of date."
    )
    args = parser.parse_args(argv)

    try:
        cv = parse_cv(_load(args.source))
        readme_path = Path(args.readme)
        current = readme_path.read_text(encoding="utf-8")
        updated = replace_block(current, render_experience(cv))
    except (OSError, http.client.HTTPException, TypeError, ValueError) as error:
        return _fail(error)

    if args.check:
        if updated != current:
            print(
                "README.md is out of date; run python3 scripts/sync_cv.py",
                file=sys.stderr,
            )
            return 1
        print("README.md is up to date")
        return 0

    if updated != current:
        try:
            _write_atomically(readme_path, updated)
        except OSError as error:
            return _fail(error)
        print(f"Updated {readme_path.name} with {len(cv.roles)} roles")
    else:
        print("README.md was already up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
