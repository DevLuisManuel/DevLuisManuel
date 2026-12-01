#!/usr/bin/env python3
"""Regenerates the experience block of README.md from the site's /cv.json.

The site (https://devluismanuel.github.io) holds the single source of truth for the CV.
This script copies its roles into README.md, between the markers
`<!-- cv:experience:start -->` and `<!-- cv:experience:end -->`.

Only the fields this script knows are rendered, so anything unexpected in the JSON
(an employer name, for example) can never reach the README.

Usage:
    python3 scripts/sync_cv.py                   # fetch the published /cv.json
    python3 scripts/sync_cv.py --source cv.json  # use a local copy instead
    python3 scripts/sync_cv.py --check           # exit 1 when README.md is out of date
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

CV_URL = "https://devluismanuel.github.io/cv.json"
START = "<!-- cv:experience:start -->"
END = "<!-- cv:experience:end -->"
README = Path(__file__).resolve().parent.parent / "README.md"
ROLE_FIELDS = ("start", "end", "title", "domain", "summary")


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


def _role(record: object) -> Role:
    if not isinstance(record, dict):
        raise TypeError("Each role must be an object")
    stack = record.get("stack")
    if not isinstance(stack, list) or not all(isinstance(item, str) for item in stack):
        raise ValueError("Expected 'stack' to be a list of strings")
    start, end, title, domain, summary = (_text(record, field) for field in ROLE_FIELDS)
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
        years, _text(payload, "careerStart"), tuple(_role(item) for item in roles)
    )


def _cell(value: str) -> str:
    return " ".join(value.split()).replace("|", "\\|")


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
    except (OSError, TypeError, ValueError) as error:
        print(f"sync_cv: {error}", file=sys.stderr)
        return 2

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
        readme_path.write_text(updated, encoding="utf-8")
        print(f"Updated {readme_path.name} with {len(cv.roles)} roles")
    else:
        print("README.md was already up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
