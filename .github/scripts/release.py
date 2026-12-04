#!/usr/bin/env python3
"""Checks and file edits for .github/workflows/release.yaml. Standard library only.

Versions are X.Y.Z, the bundled pecron-monitor version, or X.Y.Z.N for the
N-th app-only release on that pecron-monitor version (see RELEASING.md).

release.py validate VERSION         every precondition of a release
release.py manifest-absent VERSION  refuse once the release manifest is published
release.py notes VERSION            print the changelog section
release.py bump VERSION             set version (and image) in config.yaml
release.py pending                  print the top changelog version if it can be
                                    released next, otherwise nothing
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = "pecron_monitor_ha_app/config.yaml"
CHANGELOG = "pecron_monitor_ha_app/CHANGELOG.md"
DOCKERFILE = "pecron_monitor_ha_app/Dockerfile"
IMAGE = "ghcr.io/jrwagz/pecron-monitor-ha-app"

# X.Y.Z or X.Y.Z.N with N >= 1. Not "-N": Home Assistant sorts 0.8.7-1 below 0.8.7.
_NUMBER = r"(?:0|[1-9]\d*)"
_VERSION = re.compile(rf"({_NUMBER})\.({_NUMBER})\.({_NUMBER})(?:\.([1-9]\d*))?", re.ASCII)
_PIN = re.compile(r"^ARG PECRON_MONITOR_VERSION=v?(\S+)[ \t]*$", re.MULTILINE | re.ASCII)
_LIBRARY_HEADING = re.compile(r"### pecron-monitor v\d+\.\d+\.\d+ → v(\S+)", re.ASCII)
# A changelog section ends at the next version or at the link definitions.
_SECTION_END = re.compile(r"^(?:## |\[[^\]]+\]:)", re.MULTILINE)
_VERSION_LINE = re.compile(r'^version:[ \t]*["\']?([^"\'\s#]+)["\']?[^\n]*$', re.MULTILINE)


class ReleaseError(Exception):
    pass


def parse(version: str) -> tuple[int, int, int, int]:
    """Return (X, Y, Z, N), which sorts in release order; N is 0 for plain X.Y.Z."""
    match = _VERSION.fullmatch(version)
    if not match:
        raise ReleaseError(
            f"{version!r} is not an app version: use X.Y.Z (the pecron-monitor version) "
            "or X.Y.Z.N for an app-only release"
        )
    return int(match[1]), int(match[2]), int(match[3]), int(match[4] or 0)


def unparse(key: tuple[int, int, int, int]) -> str:
    x, y, z, n = key
    return f"{x}.{y}.{z}" + (f".{n}" if n else "")


def check_pin(version: str, dockerfile: str) -> None:
    """X.Y.Z must be the pecron-monitor version the Dockerfile installs."""
    match = _PIN.search(dockerfile)
    if not match:
        raise ReleaseError(f"no 'ARG PECRON_MONITOR_VERSION=' line in {DOCKERFILE}")
    library = unparse((*parse(version)[:3], 0))
    if library != match[1]:
        raise ReleaseError(
            f"{version} does not match pecron-monitor v{match[1]} in {DOCKERFILE}: "
            f"release {match[1]} or {match[1]}.N"
        )


def check_sequence(version: str, tags: list[str], run: Callable = subprocess.run) -> None:
    """Refuse a skipped build number, unless every skipped version is published."""
    released = []
    for tag in tags:
        if tag.startswith("v"):
            try:
                released.append(parse(tag[1:]))
            except ReleaseError:
                pass  # not a release tag
    new = parse(version)
    previous = max(released, default=None)
    if previous and previous[:3] == new[:3]:
        expected = (*new[:3], previous[3] + 1)
    else:
        expected = (*new[:3], 0)
    after = f" after v{unparse(previous)}" if previous else ""
    if new[3] < expected[3] or not all(
        published(unparse((*new[:3], n)), run) for n in range(expected[3], new[3])
    ):
        raise ReleaseError(
            f"the next release{after} is {unparse(expected)}, not {version}; a build number "
            "may be skipped only if every skipped version is already published"
        )


def check_layout(text: str, version: str) -> None:
    """Allow only the pecron-monitor heading, then the App heading, each at most once."""
    library = unparse((*parse(version)[:3], 0))
    seen = []
    for line in text.splitlines():
        if not seen and line.strip() and not line.startswith("###"):
            raise ReleaseError(
                f"the {version} section must start with '### pecron-monitor ...' or '### App'"
            )
        if not re.match(r"#{3,}", line):
            continue
        match = _LIBRARY_HEADING.fullmatch(line)
        if match and match[1] != library:
            raise ReleaseError(f"{line!r} must end in v{library}, the version being released")
        kind = "library" if match else "app" if line == "### App" else None
        if kind is None:
            raise ReleaseError(
                f"{line!r} is not allowed in the {version} section: use only "
                f"'### pecron-monitor vA.B.C → v{library}' and '### App'"
            )
        if kind in seen or (kind == "library" and seen):
            raise ReleaseError(
                f"in the {version} section, '### pecron-monitor' and '### App' appear "
                "at most once each, in that order"
            )
        seen.append(kind)


def config_version(config: str) -> str:
    match = _VERSION_LINE.search(config)
    if not match:
        raise ReleaseError(f"no version line in {CONFIG}")
    return match[1]


def notes(changelog: str, version: str) -> str:
    """Return the text under the version's "## [x.y.z]" heading."""
    heading = re.compile(rf"^## \[?{re.escape(version)}\]?(?:[ \t].*)?$", re.MULTILINE)
    match = heading.search(changelog)
    if not match:
        raise ReleaseError(f"{CHANGELOG} has no '## [{version}]' heading")
    rest = changelog[match.end() :]
    end = _SECTION_END.search(rest)
    body = rest[: end.start() if end else None].strip()
    if not body:
        raise ReleaseError(f"the {version} section of {CHANGELOG} is empty")
    return body + "\n"


def check_order(version: str, current: str, tags: list[str]) -> None:
    new, old = parse(version), parse(current)
    if f"v{version}" in tags:
        raise ReleaseError(f"git tag v{version} already exists")
    released = any(tag.startswith("v") for tag in tags)
    if new < old or (new == old and released):
        needed = "greater than" if released else "at least"
        raise ReleaseError(f"{version} must be {needed} the version in {CONFIG} ({current})")


def published(version: str, run: Callable = subprocess.run) -> bool:
    """Ask the registry; raise unless it clearly answers. Needs a registry login."""
    ref = f"{IMAGE}:{version}"
    result = run(["docker", "buildx", "imagetools", "inspect", ref], capture_output=True, text=True)
    if result.returncode == 0:
        return True
    output = result.stderr + result.stdout
    missing = (f"{ref}: not found", "manifest unknown", "MANIFEST_UNKNOWN")
    if not any(text in output for text in missing):
        raise ReleaseError(f"could not check whether {ref} exists: {output.strip()}")
    return False


def check_manifest_absent(version: str, run: Callable = subprocess.run) -> None:
    if published(version, run):
        raise ReleaseError(f"{IMAGE}:{version} is already published; a published tag never changes")


def bump(config: str, version: str) -> str:
    """Set the version and, if there is none yet, add the image key after it."""
    config_version(config)  # fail loudly if there is nothing to replace
    lines = f'version: "{version}"'
    if not re.search(r"^image:", config, re.MULTILINE):
        lines += f"\nimage: {IMAGE}"
    return _VERSION_LINE.sub(lambda _: lines, config, count=1)


def git_tags(root: Path) -> list[str]:
    result = subprocess.run(
        ["git", "-C", str(root), "tag", "--list"], capture_output=True, text=True, check=True
    )
    return result.stdout.split()


def pending(changelog: str, current: str, tags: list[str]) -> str | None:
    """Return the top changelog version if check_order allows releasing it."""
    headings = re.finditer(r"^## \[?([^\]\s]+)\]?(?:[ \t].*)?$", changelog, re.MULTILINE)
    candidate = next((h[1] for h in headings if h[1].lower() != "unreleased"), None)
    if candidate is None:
        return None
    try:
        parse(candidate)
        check_order(candidate, current, tags)
    except ReleaseError:
        return None
    return candidate


def main(argv: list[str], root: Path = ROOT, run: Callable = subprocess.run) -> int:
    commands = ("validate", "manifest-absent", "notes", "bump")
    if argv == ["pending"]:
        try:
            current = config_version((root / CONFIG).read_text(encoding="utf-8"))
            changelog = (root / CHANGELOG).read_text(encoding="utf-8")
            version = pending(changelog, current, git_tags(root))
        except (ReleaseError, OSError, subprocess.CalledProcessError) as e:
            print(f"::error::{e}", file=sys.stderr)
            return 1
        if version:
            print(version)
        return 0
    if len(argv) != 2 or argv[0] not in commands:
        print(f"usage: release.py {'|'.join(commands)} VERSION | pending", file=sys.stderr)
        return 2
    command, version = argv
    try:
        parse(version)
        if command == "validate":
            try:
                dockerfile = (root / DOCKERFILE).read_text(encoding="utf-8")
            except FileNotFoundError:
                raise ReleaseError(f"{DOCKERFILE} does not exist") from None
            check_pin(version, dockerfile)
            current = config_version((root / CONFIG).read_text(encoding="utf-8"))
            tags = git_tags(root)
            check_order(version, current, tags)
            check_sequence(version, tags, run)
            section = notes((root / CHANGELOG).read_text(encoding="utf-8"), version)
            check_layout(section, version)
            check_manifest_absent(version, run)
            print(f"{version} can be released")
        elif command == "manifest-absent":
            check_manifest_absent(version, run)
        elif command == "notes":
            print(notes((root / CHANGELOG).read_text(encoding="utf-8"), version), end="")
        else:
            path = root / CONFIG
            path.write_text(bump(path.read_text(encoding="utf-8"), version), encoding="utf-8")
    except (ReleaseError, OSError, subprocess.CalledProcessError) as e:
        print(f"::error::{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
