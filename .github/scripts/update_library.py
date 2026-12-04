#!/usr/bin/env python3
"""The pecron-monitor update for .github/workflows/library-update.yaml. Standard library only.

update_library.py plan                       print the update as JSON, or {} if there is none
update_library.py apply [--body-file PATH]   also edit the Dockerfile and CHANGELOG.md, and
                                             write the pull request body to PATH

The JSON is {"current", "target", "current_sha", "sha"}, plus "unreleased": true when
"## [Unreleased]" has entries. Upstream release text only reaches CHANGELOG.md.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

import release
from release import _PIN, CHANGELOG, DOCKERFILE, ROOT, ReleaseError, parse, unparse

UPSTREAM = "attractify-logan/pecron-monitor"
_TAG = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
_SHA = re.compile(r"[0-9a-f]{40}")
_SHA_LINE = re.compile(r"^ARG PECRON_MONITOR_SHA=(\S*)[ \t]*$", re.MULTILINE)
_UNRELEASED = re.compile(r"^## \[?unreleased\]?(?:[ \t].*)?$", re.MULTILINE | re.IGNORECASE)

_KINDS = {
    "fixed": "Fixed:",
    "added": "Added:",
    "changed": "Changed:",
    "removed": "Removed:",
    "security": "Fixed:",
    "deprecated": "Changed:",
}
_HEADING = re.compile(r" {0,3}#{1,6}(?:[ \t].*)?")
_FENCE = re.compile(r"(`{3,}(?=[^`]*$)|~{3,})")  # "```x``` y" is a code span
_BULLET = re.compile(r"(?:[-*+]|[0-9]+\.)[ \t]+(.*)")
_CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f\x85\u2028\u2029]")
_TICKS = re.compile(r"`+")
# GitHub links a reference or mention after anything but an ASCII letter or digit,
# whatever Markdown suggests. A URL is kept whole only where GitHub is sure to
# autolink it: at the start or after a space or "(", with a plain host name.
_URL = (
    r"(?<![^\s(])(?:https?://|www\.(?=[A-Za-z0-9-]+\.))"
    r"[A-Za-z0-9][A-Za-z0-9-]*(?:\.[A-Za-z0-9-]+)*(?![A-Za-z0-9_@#-])(?:[/?#:][^\s<>()\[\]`]*)?"
)
_REFERENCE = re.compile(
    rf"(?P<url>{_URL})"
    r"|(?P<amp>&)"
    # "#1" before a URL is still linked.
    r"|(?<![A-Za-z0-9])(?:#|(?i:GH)-)(?P<issue>[0-9]+)(?!(?!https?:|www\.)[A-Za-z0-9])"
    # "@a#1" and "@#1" are one token: rewriting half of it would link the rest.
    r"|(?<![A-Za-z0-9])(?P<mention>@[@#]*[A-Za-z0-9][A-Za-z0-9-]*"
    r"(?:/[A-Za-z0-9_.-]+)?(?:[@#]+[A-Za-z0-9-]+)*)"
)
# Longer upstream bullets are cut: the span scan is quadratic.
_MAX_BULLET = 4000


def bullets(body: str | None) -> list[str]:
    """Flat "- Prefix text" bullets from the Keep a Changelog sections of a release body."""
    body = (body or "").replace("\r\n", "\n").replace("\r", "\n")
    out: list[list[str]] = []
    prefix = fence = current = None
    for line in body.split("\n"):  # not splitlines(): it splits on more than "\n"
        stripped = line.strip()
        if fence:
            if stripped.startswith(fence) and stripped.strip(fence[0]) == "":
                fence = None
            continue
        if opener := _FENCE.match(stripped):
            fence, current = opener[1], None
            continue
        if _HEADING.fullmatch(line):
            kind = stripped.strip("#").strip().rstrip(":").strip().lower()
            prefix, current = _KINDS.get(kind), None
            continue
        if prefix is None:
            continue
        if item := _BULLET.fullmatch(stripped):
            current = [prefix, item[1]]
            out.append(current)
        elif not stripped:
            current = None
        elif current:
            current[1] += " " + stripped
    return [f"- {p} {neutralize(_CONTROL.sub(' ', text).strip()[:_MAX_BULLET])}" for p, text in out]


def _in_destination(before: str) -> bool:
    """Whether a link destination or title opened by "](" is still open."""
    start = before.rfind("](")
    if start < 0:
        return False
    depth = 0
    for char in before[start + 1 :]:
        depth += {"(": 1, ")": -1}.get(char, 0)
        if not depth:
            return False
    return True


def _in_url(before: str) -> bool:
    token = re.split(r"[\s<]", before)[-1]
    return "://" in token or "www." in token


def _encode_url_ticks(text: str) -> str:
    """Encode backticks that belong to a URL: GitHub does not read them as code."""
    out, pos, opener = "", 0, 0
    for run in _TICKS.finditer(text):
        out += text[pos : run.start()]
        pos = run.end()
        if opener:  # inside a code span, only a run of the same length matters
            opener = 0 if len(run[0]) == opener else opener
            out += run[0]
        elif _in_url(out) or _in_destination(out):
            out += "%60" * len(run[0])
        else:
            n = len(run[0]) - (len(out) - len(out.rstrip("\\"))) % 2
            later = (len(r[0]) for r in _TICKS.finditer(text, pos))
            opener = n if n and n in later else 0
            out += run[0]
    return out + text[pos:]


def _code_spans(text: str) -> list[tuple[int, int]] | None:
    """The CommonMark code spans, or None unless every backtick run belongs to one."""
    spans, pos = [], 0
    while run := _TICKS.search(text, pos):
        if (len(text[: run.start()]) - len(text[: run.start()].rstrip("\\"))) % 2:
            return None  # an escaped backtick is a literal one
        close = next(
            (r for r in _TICKS.finditer(text, run.end()) if len(r[0]) == len(run[0])), None
        )
        if not close:
            return None
        spans.append((run.start(), close.end()))
        pos = close.end()
    return spans


def neutralize(text: str) -> str:
    """Defuse references, mentions, HTML and images outside CommonMark code spans."""
    text = _encode_url_ticks(text)
    spans = _code_spans(text)
    if spans is None:
        # GitHub does not pair the rest as CommonMark does once one run has no
        # closer, so drop the code formatting and treat it all as plain text.
        text, spans = text.replace("`", "'"), []

    def defuse(m: re.Match) -> str:
        if m["url"]:
            return m[0]  # GitHub does not decode entities in a bare URL
        if m["amp"]:
            return "&amp;"  # "&#64;name" would render as a mention
        if m["issue"]:
            return f"{UPSTREAM}#{m['issue']}"
        # A neighbouring backtick would lengthen the run, a backslash would escape
        # it, and "$`...`$" is math.
        before = " " if m.string[: m.start()].endswith(("`", "\\", "$")) else ""
        after = " " if m.string.startswith(("`", "$"), m.end()) else ""
        return f"{before}`{m['mention']}`{after}"

    def plain(start: int, end: int) -> str:
        # One character of context, to pad and to judge what precedes a reference.
        left, right = text[start - 1 : start] if start else "", text[end : end + 1]
        part = _REFERENCE.sub(defuse, left + text[start:end] + right)
        part = part[len(left) : len(part) - len(right)]
        return re.sub(r"!+\[", "[", part.replace("<", "&lt;"))

    out, pos = [], 0
    for start, end in spans:
        out += [plain(pos, start), text[start:end]]
        pos = end
    return "".join(out) + plain(pos, len(text))


def _output(run: Callable, args: list[str]) -> str:
    # CLICOLOR_FORCE would make gh color its JSON even into a pipe.
    env = {**os.environ, "CLICOLOR_FORCE": "0"}
    result = run(args, capture_output=True, text=True, env=env)
    if result.returncode:
        raise ReleaseError(f"{' '.join(args[:2])} failed: {result.stderr.strip()}")
    return result.stdout


def releases(run: Callable) -> list[tuple[tuple[int, int, int, int], str | None]]:
    """Published X.Y.Z upstream releases, as (version, body), in release order."""
    pages = json.loads(
        _output(run, ["gh", "api", "--paginate", "--slurp", f"repos/{UPSTREAM}/releases"])
    )
    kept = []
    for item in (item for page in pages for item in page):
        tag = item["tag_name"]
        if item["draft"] or item["prerelease"] or not _TAG.fullmatch(tag):
            continue
        try:
            kept.append((parse(tag[1:]), item["body"]))
        except ReleaseError:
            continue
    return sorted(kept, key=lambda k: k[0])


def tag_sha(version: str, run: Callable) -> str:
    """The commit of the upstream tag: the peeled line of an annotated tag, if present."""
    ref = f"refs/tags/v{version}"
    output = _output(run, ["git", "ls-remote", f"https://github.com/{UPSTREAM}", ref, ref + "^{}"])
    shas = {name: sha for sha, _, name in (line.partition("\t") for line in output.splitlines())}
    sha = shas.get(ref + "^{}", shas.get(ref, ""))
    if not _SHA.fullmatch(sha):
        raise ReleaseError(f"no commit SHA for v{version} upstream: {sha!r}")
    return sha


def unreleased_end(changelog: str) -> tuple[int, bool]:
    """Where the "## [Unreleased]" section ends, and whether it has entries."""
    heading = _UNRELEASED.search(changelog)
    if not heading:
        raise ReleaseError(f"{CHANGELOG} has no '## [Unreleased]' heading")
    end = release._SECTION_END.search(changelog, heading.end())
    end = end.start() if end else len(changelog)
    return end, bool(changelog[heading.end() : end].strip())


def plan(root: Path, run: Callable) -> tuple[dict, list]:
    dockerfile = (root / DOCKERFILE).read_text(encoding="utf-8")
    pin, sha_line = _PIN.search(dockerfile), _SHA_LINE.search(dockerfile)
    if not pin or not sha_line or not _SHA.fullmatch(sha_line[1]):
        raise ReleaseError(f"{DOCKERFILE} has no pecron-monitor version and commit SHA")
    current = parse(pin[1])
    covered = [(v, body) for v, body in releases(run) if v > current]
    if not covered:
        return {}, []
    target = unparse(covered[-1][0])
    info = {
        "current": unparse(current),
        "target": target,
        "current_sha": sha_line[1],
        "sha": tag_sha(target, run),
    }
    if unreleased_end((root / CHANGELOG).read_text(encoding="utf-8"))[1]:
        info["unreleased"] = True
    return info, covered


def section(info: dict, covered: list, today: date) -> str:
    lines = [
        f"## [{info['target']}] - {today.isoformat()}",
        "",
        f"### pecron-monitor v{info['current']} → v{info['target']}",
        "",
    ]
    for version, body in covered:
        tag = f"v{unparse(version)}"
        lines.append(f"- [pecron-monitor {tag}](https://github.com/{UPSTREAM}/releases/tag/{tag}).")
        lines += bullets(body)
    return "\n".join(lines) + "\n"


def apply(root: Path, info: dict, covered: list, today: date) -> None:
    path = root / DOCKERFILE
    text = path.read_text(encoding="utf-8")
    text = _PIN.sub(lambda _: f"ARG PECRON_MONITOR_VERSION=v{info['target']}", text, count=1)
    text = _SHA_LINE.sub(lambda _: f"ARG PECRON_MONITOR_SHA={info['sha']}", text, count=1)
    path.write_text(text, encoding="utf-8")

    path = root / CHANGELOG
    text = path.read_text(encoding="utf-8")
    end, _ = unreleased_end(text)
    head, tail = text[:end].rstrip("\n") + "\n\n", text[end:]
    new = section(info, covered, today)
    path.write_text(head + new + ("\n" + tail if tail else ""), encoding="utf-8")

    written = release.notes(path.read_text(encoding="utf-8"), info["target"])
    release.check_layout(written, info["target"])


def pr_body(info: dict) -> str:
    """Built only from validated values, never from upstream text."""
    target, sha = info["target"], info["sha"]
    body = (
        f"Merging this releases {target}: the Auto release workflow starts on merge "
        "(RELEASING.md).\n\n"
        f"Pinned commit: `{sha}`. Review the code changes, not only the changelog:\n"
        f"https://github.com/{UPSTREAM}/compare/{info['current_sha']}...{sha}\n\n"
        "Before merging: edit the changelog section to describe what users notice (and its "
        "date if the PR has waited), update DOCS.md if options or behavior changed, and "
        "decide on `breaking_versions` (it goes in the go-live PR).\n"
    )
    if info.get("unreleased"):
        body += (
            "\n`## [Unreleased]` has entries. Move them under `### App` in this section before "
            "merging, or the release ships without listing them.\n"
        )
    return body


def main(
    argv: list[str], root: Path = ROOT, run: Callable = subprocess.run, today: date | None = None
) -> int:
    body_file = None
    if len(argv) == 3 and argv[:2] == ["apply", "--body-file"]:
        argv, body_file = ["apply"], Path(argv[2])
    if argv not in (["plan"], ["apply"]):
        print("usage: update_library.py plan | apply [--body-file PATH]", file=sys.stderr)
        return 2
    try:
        info, covered = plan(root, run)
        if argv == ["apply"] and info:
            apply(root, info, covered, today or datetime.now(UTC).date())
            if body_file:
                body_file.write_text(pr_body(info), encoding="utf-8")
    except (ReleaseError, OSError, ValueError) as e:
        print(f"::error::{e}", file=sys.stderr)
        return 1
    print(json.dumps(info))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
