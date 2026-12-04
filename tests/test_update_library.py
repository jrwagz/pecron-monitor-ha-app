"""The pecron-monitor update (.github/scripts/update_library.py), with no network."""

import json
import shutil
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".github/scripts"))
import release  # noqa: E402
import update_library  # noqa: E402

SHA_OLD = "b55d971fe6eea02e8f81f762709a6a0d1b0bf28a"
SHA_NEW = "0123456789abcdef0123456789abcdef01234567"
TODAY = date(2027, 1, 15)
LINK = "https://github.com/attractify-logan/pecron-monitor/releases/tag/"

# gh api repos/attractify-logan/pecron-monitor/releases/tags/v0.8.7 --jq .body
V087 = (
    "## Fixed\n\n- **Local TCP session reuse on fast poll cycles (#122, #123, thanks @jrwagz).** "
    "`_poll_local_tcp()` now keeps the open TCP session across cycles when "
    "`poll_interval < 25 s` and transparently reconnects once if the device drops the socket "
    "between polls, avoiding the periodic 4th-cycle `Connection closed` failure caused by rapid "
    "connect/close churn on devices with small session tables (verified across two F1000LFP "
    "units and one F3000LFP at `poll_interval=10`). Slower cadences (`>= 25 s`) continue to "
    "close after each read so idle sockets do not sit in `CLOSE_WAIT`, control writes still run "
    "on a fresh session under `_local_session_lock`, and shutdown (`run()`, `status_once()`, "
    "`one_shot_command()`) closes kept-open transports cleanly.\n\n## Upgrade\n\n```bash\n"
    "git pull\npip3 install -e .\n```\n\nThen restart the service. Docker users should rebuild "
    "their image after pulling.\n\n## Verification\n\n- 779 tests passed, 6 skipped across "
    "Python 3.9–3.12 (`pytest`), including regression tests for fast-poll session reuse, "
    "transparent reconnect on peer EOF/exception, post-data peer close, half-open empty-read "
    "disconnect, the 25 s threshold boundary, and shutdown cleanup.\n- `ruff check .`, "
    "`ruff format --check .`, and version consistency checks passed in CI.\n"
)


def rel(tag, body="## Fixed\n\n- A fix.\n", draft=False, prerelease=False):
    return {"tag_name": tag, "body": body, "draft": draft, "prerelease": prerelease}


def upstream(*pages, ls_remote=None):
    """A fake subprocess.run: gh api answers with the pages, git ls-remote with ls_remote."""

    def run(args, **_kwargs):
        if args[0] == "gh":
            return subprocess.CompletedProcess(args, 0, json.dumps(list(pages)), "")
        assert args[:2] == ["git", "ls-remote"]
        out = f"{SHA_NEW}\t{args[3]}\n" if ls_remote is None else ls_remote
        return subprocess.CompletedProcess(args, 0, out, "")

    return run


@pytest.fixture
def repo(tmp_path):
    app = tmp_path / "pecron_monitor_ha_app"
    app.mkdir()
    (app / "config.yaml").write_text('version: "0.8.6"\n')
    (app / "Dockerfile").write_text(
        f"FROM x\nARG PECRON_MONITOR_VERSION=v0.8.6\nARG PECRON_MONITOR_SHA={SHA_OLD}\nRUN y\n"
    )
    (app / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [Unreleased]\n\n## [0.8.6] - 2026-01-01\n\n### App\n\n- Old.\n"
    )
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def files(repo):
    return [(repo / p).read_bytes() for p in (release.DOCKERFILE, release.CHANGELOG)]


def apply(repo, run, capsys, *extra):
    code = update_library.main(["apply", *extra], repo, run, TODAY)
    captured = capsys.readouterr()
    return code, (json.loads(captured.out) if code == 0 else captured.err)


def new_section(repo, version="0.8.8"):
    return release.notes((repo / release.CHANGELOG).read_text(), version)


def test_target_and_covered_releases(repo, capsys):
    run = upstream(
        [rel("v0.8.5"), rel("v0.8.8", "## Added\n\n- Eight.\n")],
        [
            rel("v0.8.7", "## Fixed\n\n- Seven.\n"),
            rel("v0.9.0-rc1", prerelease=True),
            rel("v0.9.0", draft=True),
        ],
    )
    code, info = apply(repo, run, capsys)
    assert code == 0
    assert info == {"current": "0.8.6", "target": "0.8.8", "current_sha": SHA_OLD, "sha": SHA_NEW}
    assert new_section(repo) == (
        "### pecron-monitor v0.8.6 → v0.8.8\n\n"
        f"- [pecron-monitor v0.8.7]({LINK}v0.8.7).\n- Fixed: Seven.\n"
        f"- [pecron-monitor v0.8.8]({LINK}v0.8.8).\n- Added: Eight.\n"
    )
    dockerfile = (repo / release.DOCKERFILE).read_text()
    assert dockerfile == (
        f"FROM x\nARG PECRON_MONITOR_VERSION=v0.8.8\nARG PECRON_MONITOR_SHA={SHA_NEW}\nRUN y\n"
    )
    changelog = (repo / release.CHANGELOG).read_text()
    assert changelog.startswith("# Changelog\n\n## [Unreleased]\n\n## [0.8.8] - 2027-01-15\n")
    assert changelog.endswith("\n\n## [0.8.6] - 2026-01-01\n\n### App\n\n- Old.\n")


def test_the_section_passes_the_release_checks(repo, capsys):
    run = upstream([rel("v0.8.7"), rel("v0.8.8")])
    assert apply(repo, run, capsys)[0] == 0
    release.check_layout(new_section(repo), "0.8.8")
    assert release.main(["notes", "0.8.8"], repo) == 0
    assert capsys.readouterr().out == new_section(repo)


def test_no_update(repo, capsys):
    run = upstream([rel("v0.8.6"), rel("v0.8.5")])
    before = files(repo)
    assert update_library.main(["plan"], repo, run) == 0
    assert capsys.readouterr().out == "{}\n"
    body = repo / "body.md"
    assert apply(repo, run, capsys, "--body-file", str(body)) == (0, {})
    assert files(repo) == before
    assert not body.exists()


def test_both_pages_are_read(repo, capsys):
    assert apply(repo, upstream([rel("v0.8.7")], [rel("v0.8.8")]), capsys)[1]["target"] == "0.8.8"


@pytest.mark.parametrize("tag", ["v0.08.1", "v0.9.٣", "v0.9.0.1", "0.9.0", "v0.9"])
def test_tags_that_are_not_versions_are_skipped(repo, capsys, tag):
    assert apply(repo, upstream([rel("v0.8.7"), rel(tag)]), capsys)[1]["target"] == "0.8.7"


def test_annotated_tag_uses_the_peeled_commit(repo, capsys):
    ref = "refs/tags/v0.8.7"
    ls_remote = f"{'a' * 40}\t{ref}\n{SHA_NEW}\t{ref}^{{}}\n"
    assert apply(repo, upstream([rel("v0.8.7")], ls_remote=ls_remote), capsys)[1]["sha"] == SHA_NEW


@pytest.mark.parametrize("ls_remote", ["", f"{'G' * 40}\trefs/tags/v0.8.7\n", "abc\trefs/x\n"])
def test_bad_sha_leaves_the_files_untouched(repo, capsys, ls_remote):
    before = files(repo)
    code, err = apply(repo, upstream([rel("v0.8.7")], ls_remote=ls_remote), capsys)
    assert code == 1
    assert "::error::no commit SHA for v0.8.7" in err
    assert files(repo) == before


def test_missing_unreleased_heading_is_an_error(repo, capsys):
    path = repo / release.CHANGELOG
    path.write_text(path.read_text().replace("## [Unreleased]\n\n", ""))
    code, err = apply(repo, upstream([rel("v0.8.7")]), capsys)
    assert code == 1
    assert "no '## [Unreleased]' heading" in err


def test_unreleased_entries_stay_in_place(repo, capsys, tmp_path):
    path = repo / release.CHANGELOG
    path.write_text(path.read_text().replace("## [Unreleased]\n", "## [Unreleased]\n\n- Pending."))
    code, info = apply(
        repo, upstream([rel("v0.8.7")]), capsys, "--body-file", str(tmp_path / "body.md")
    )
    assert code == 0
    assert info["unreleased"] is True
    assert path.read_text().startswith(
        "# Changelog\n\n## [Unreleased]\n\n- Pending.\n\n## [0.8.7] - 2027-01-15\n"
    )


def test_pr_body_has_no_upstream_text(repo, capsys, tmp_path):
    body = tmp_path / "body.md"
    run = upstream([rel("v0.8.7", "## Fixed\n\n- UPSTREAM TEXT\n")])
    assert apply(repo, run, capsys, "--body-file", str(body))[0] == 0
    text = body.read_text()
    assert "UPSTREAM" not in text
    assert "Merging this releases 0.8.7: the Auto release workflow starts on merge" in text
    assert f"Pinned commit: `{SHA_NEW}`" in text
    compare = f"https://github.com/attractify-logan/pecron-monitor/compare/{SHA_OLD}...{SHA_NEW}"
    assert compare in text
    assert "Unreleased" not in text


def test_the_real_v087_release(repo, capsys):
    assert apply(repo, upstream([rel("v0.8.7", V087)]), capsys)[0] == 0
    lines = new_section(repo, "0.8.7").splitlines()
    assert lines[:3] == [
        "### pecron-monitor v0.8.6 → v0.8.7",
        "",
        f"- [pecron-monitor v0.8.7]({LINK}v0.8.7).",
    ]
    assert len(lines) == 4
    bullet = lines[3]
    assert bullet.startswith("- Fixed: **Local TCP session reuse")
    assert "attractify-logan/pecron-monitor#122" in bullet
    assert "attractify-logan/pecron-monitor#123" in bullet
    assert "thanks `@jrwagz`)" in bullet
    for span in ("`poll_interval < 25 s`", "`>= 25 s`", "`_poll_local_tcp()`"):
        assert span in bullet


def bullet(body):
    (line,) = update_library.bullets(body)
    return line


@pytest.mark.parametrize(
    "text,expected",
    [
        (
            "#12 and GH-12",
            "attractify-logan/pecron-monitor#12 and attractify-logan/pecron-monitor#12",
        ),
        ("thanks @someone and @org/team", "thanks `@someone` and `@org/team`"),
        ("<!-- x --> <img>", "&lt;!-- x --> &lt;img>"),
        ("![a](u)", "[a](u)"),
        ("!![a](u)", "[a](u)"),
        ("\u00e9@x \u00e9#12", "\u00e9`@x` \u00e9attractify-logan/pecron-monitor#12"),
        (
            "&#64;x &#35;12",
            "&amp;attractify-logan/pecron-monitor#64;x &amp;attractify-logan/pecron-monitor#35;12",
        ),
        ("@a`` <img> ``", "`@a` `` <img> ``"),
        ("`` <!-- h --> ``@b", "`` <!-- h --> `` `@b`"),
        ("\\@x", "\\ `@x`"),
        ("@x@y", "`@x@y`"),
        (
            "The ``` parser handles `a` and `@y #1`.",
            "The ''' parser handles 'a' and '`@y` attractify-logan/pecron-monitor#1'.",
        ),
        ("https://e.com/p?q=1&r=2 a & b", "https://e.com/p?q=1&r=2 a &amp; b"),
        ("$@y$ http://-GH-1", "$ `@y` $ http://-attractify-logan/pecron-monitor#1"),
        ('"www.x.com/@y" e.g.www.x.com/@y', '"www.x.com/`@y`" e.g.www.x.com/`@y`'),
        ("http://x_y.com/@z http://@z", "http://x_y.com/`@z` http://`@z`"),
        ("https://#1", "https://attractify-logan/pecron-monitor#1"),
        ("@x#1 @#5 @x/t#1", "`@x#1` `@#5` `@x/t#1`"),
        ("#1www.x.com", "attractify-logan/pecron-monitor#1www.x.com"),
        ("(www.x.com/@y) https://x.com/#1", "(www.x.com/@y) https://x.com/#1"),
        ("_@x_ __#2__", "_`@x`_ __attractify-logan/pecron-monitor#2__"),
        (
            "#1/#2 @a/@b",
            "attractify-logan/pecron-monitor#1/attractify-logan/pecron-monitor#2 `@a`/`@b`",
        ),
        (
            "&#1 &GH-1 a.@x",
            "&amp;attractify-logan/pecron-monitor#1 &amp;attractify-logan/pecron-monitor#1 a.`@x`",
        ),
        ("[a](u`) <!-- x --> `", "[a](u%60) &lt;!-- x --> '"),
        ('[a](u "`") <b> `', '[a](u "%60") &lt;b> \''),
        ("https://e/`x @y `", "https://e/%60x `@y` '"),
        ("www.e.com/`x <b> `", "www.e.com/%60x &lt;b> '"),
        ("`https://e/` <b>", "`https://e/` &lt;b>"),
        ("https://x/@scope/pkg a@b.com a/b#1", "https://x/@scope/pkg a@b.com a/b#1"),
        ("`#12 GH-12 @someone <!-- x --> <img> ![a](u)`", None),
        ("``<!-- x -->` <!-- y -->", "''&lt;!-- x -->' &lt;!-- y -->"),
        ("`` a ` @x ``", None),
        ("a ` b @x", "a ' b `@x`"),
        ("\\`<!-- x -->`", "\\'&lt;!-- x -->'"),
    ],
    ids=[
        "issues",
        "mentions",
        "html",
        "image",
        "double-bang",
        "non-ascii-before",
        "entities",
        "tick-after-mention",
        "tick-before-mention",
        "backslash",
        "chained",
        "unmatched-run",
        "url-query",
        "math-and-hyphen-host",
        "unlinked-www",
        "bad-host",
        "no-host",
        "mention-then-issue",
        "issue-then-url",
        "real-urls",
        "emphasis",
        "slash-lists",
        "after-ampersand-or-dot",
        "tick-in-destination",
        "tick-in-title",
        "tick-in-url",
        "tick-in-www",
        "url-in-code",
        "not-references",
        "code-span",
        "unequal-ticks",
        "double-span",
        "stray-tick",
        "escaped-tick",
    ],
)
def test_neutralize(text, expected):
    assert bullet(f"## Fixed\n- {text}") == f"- Fixed: {expected or text}"


def test_carriage_returns_cannot_inject_headings(repo, capsys):
    run = upstream([rel("v0.8.7", "## Fixed\r- a\r## [9.9.9]\r- b")])
    assert apply(repo, run, capsys)[0] == 0
    assert "## [9.9.9]" not in (repo / release.CHANGELOG).read_text()


def test_control_characters_become_spaces():
    assert bullet("## Fixed\n- a\x0bb\x1cc d\x85e") == "- Fixed: a b c d e"


def test_sections_and_bullets():
    body = (
        "Intro\n- skipped\n"
        "### Added:\n- one\n  * nested\n    wrapped\n\n  continued paragraph\n"
        "+ plus\n1. numbered\n"
        "## Security\n- sec\n## Deprecated\n- dep\n## Changed\n- chg\n## Removed\n- rem\n"
        "## Upgrade\n- skipped\n"
        "## Fixed\n~~~\n- in fence\n## Not a heading\n~~~\n- after fence\n"
    )
    assert update_library.bullets(body) == [
        "- Added: one",
        "- Added: nested wrapped",
        "- Added: plus",
        "- Added: numbered",
        "- Fixed: sec",
        "- Changed: dep",
        "- Changed: chg",
        "- Removed: rem",
        "- Fixed: after fence",
    ]


def test_an_inline_code_span_is_not_a_fence():
    assert update_library.bullets("## Fixed\n```x``` inline\n- a") == ["- Fixed: a"]


@pytest.mark.parametrize("text", ["://" * 40000 + " " + "`a" * 9000, "](" + "`a" * 60000])
def test_a_hostile_bullet_does_not_stall(text):
    start = time.monotonic()
    update_library.bullets("## Fixed\n- " + text)
    assert time.monotonic() - start < 10


def test_null_body_gives_only_the_link(repo, capsys):
    assert apply(repo, upstream([rel("v0.8.7", None)]), capsys)[0] == 0
    assert new_section(repo, "0.8.7").splitlines()[2:] == [
        f"- [pecron-monitor v0.8.7]({LINK}v0.8.7)."
    ]


@pytest.mark.parametrize("argv", [[], ["apply", "x"], ["plan", "--body-file", "x"], ["run"]])
def test_usage(argv):
    assert update_library.main(argv) == 2


def test_apply_on_a_copy_of_the_repository(tmp_path, capsys):
    """Only the two pins and one changelog section change, and the repository tests still pass."""
    listed = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        check=True,
    ).stdout.decode()
    copy = tmp_path / "repo"
    for name in filter(None, listed.split("\0")):
        if (ROOT / name).is_file():
            (copy / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, copy / name)
    git = ["git", "-C", str(copy), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "-c", "commit.gpgsign=false", "commit", "-qm", "c"], check=True)

    current = release._PIN.search((copy / release.DOCKERFILE).read_text())[1]
    x, y, z, _ = release.parse(current)
    target = f"v{x}.{y}.{z + 1}"
    assert update_library.main(["apply"], copy, upstream([rel(target, V087)]), TODAY) == 0
    capsys.readouterr()

    stat = subprocess.run([*git, "diff", "--numstat"], capture_output=True, text=True, check=True)
    changes = {
        path: (added, deleted)
        for added, deleted, path in (line.split("\t") for line in stat.stdout.splitlines())
    }
    assert changes.keys() == {release.DOCKERFILE, release.CHANGELOG}
    assert changes[release.DOCKERFILE] == ("2", "2")
    assert changes[release.CHANGELOG][1] == "0"
    diff = subprocess.run(
        [*git, "diff", "-U0", "--", release.DOCKERFILE], capture_output=True, text=True, check=True
    ).stdout
    added = [line for line in diff.splitlines() if line.startswith("+ARG")]
    assert [line.split("=")[0] for line in added] == [
        "+ARG PECRON_MONITOR_VERSION",
        "+ARG PECRON_MONITOR_SHA",
    ]
    tests = subprocess.run(
        [
            *(sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"),
            "tests/test_pins.py",
            "tests/test_release.py",
        ],
        cwd=copy,
        capture_output=True,
        text=True,
    )
    assert tests.returncode == 0, tests.stdout + tests.stderr
