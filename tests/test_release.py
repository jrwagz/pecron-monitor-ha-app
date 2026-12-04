"""The release workflow's preconditions and file edits (.github/scripts/release.py)."""

import importlib.util
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release", ROOT / ".github/scripts/release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

CHANGELOG = """# Changelog

## [Unreleased]

## [0.2.0] - 2027-01-01

### Added

- Second.

## 0.1.0

- First.

[0.2.0]: https://example.com
"""


FORMAT = "is not an app version"
SEQUENCE = "the next release"


def registry(returncode=1, stderr=None, published=None):
    """Answer every ref the same, or, with published, "not found" for any other tag."""

    def run(args, **_kwargs):
        ref = args[-1]
        if published is not None:
            found = ref.rsplit(":", 1)[1] in published
            return subprocess.CompletedProcess(
                args, 0 if found else 1, "", f"ERROR: {ref}: not found\n"
            )
        text = f"ERROR: {ref}: not found\n" if stderr is None else stderr
        return subprocess.CompletedProcess(args, returncode, "", text)

    return run


def section(version, body="### App\n\n- Changed.\n"):
    return f"## [{version}] - 2027-01-01\n\n{body}\n"


RELEASED = ["0.8.7", "0.8.7.1", "0.8.7.2", "0.8.7.10", "0.8.8", "0.8.8.1"]


@pytest.fixture
def repo(tmp_path):
    app = tmp_path / "pecron_monitor_ha_app"
    app.mkdir()
    (app / "config.yaml").write_text('name: x\nversion: "0.5.0"\nslug: x\n')
    (app / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [Unreleased]\n\n" + "".join(section(v) for v in RELEASED)
    )
    pin(tmp_path, "v0.8.7")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def pin(repo, version):
    (repo / release.DOCKERFILE).write_text(
        f"FROM x\nARG PECRON_MONITOR_VERSION={version}\nARG PECRON_MONITOR_SHA=abc\n"
    )


def tag(repo, name):
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(
        [*git, "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "c"],
        check=True,
    )
    subprocess.run([*git, "-c", "tag.gpgsign=false", "tag", name], check=True)


@pytest.mark.parametrize("version", ["0.8.7", "0.8.7.1", "0.8.7.10", "10.20.30"])
def test_version_accepted(version):
    release.parse(version)


@pytest.mark.parametrize(
    "version",
    [
        "",
        "1.0",
        "v1.0.0",
        "01.0.0",
        "1.0.0+build",
        "1.0.0\n",
        "0.8.7-1",
        "0.8.7.0",
        "0.8.7.01",
        "0.8.7-rc.1",
        "0.8.7.1.1",
        "0.8.7.1\u0663",
    ],
)
def test_version_rejected(version):
    with pytest.raises(release.ReleaseError, match=FORMAT):
        release.parse(version)


@pytest.mark.parametrize("version", ["0.8.7-1", "0.8.7.0"])
def test_validate_refuses_the_format(repo, capsys, version):
    assert release.main(["validate", version], repo, registry()) == 1
    assert FORMAT in capsys.readouterr().err


def test_release_order():
    ordered = ["0.5.0", "0.8.7", "0.8.7.1", "0.8.7.2", "0.8.7.10", "0.8.8", "0.10.0"]
    assert sorted(reversed(ordered), key=release.parse) == ordered


def test_version_must_match_the_pin(repo, capsys):
    assert release.main(["validate", "0.8.8"], repo, registry()) == 1
    err = capsys.readouterr().err
    assert "0.8.8 does not match pecron-monitor v0.8.7" in err
    assert release.DOCKERFILE in err


def test_missing_pin_is_refused(repo, capsys):
    (repo / release.DOCKERFILE).write_text("FROM x\n")
    assert release.main(["validate", "0.8.7"], repo, registry()) == 1
    assert "no 'ARG PECRON_MONITOR_VERSION=' line" in capsys.readouterr().err


def test_missing_dockerfile_is_refused(repo, capsys):
    (repo / release.DOCKERFILE).unlink()
    assert release.main(["validate", "0.8.7"], repo, registry()) == 1
    assert f"{release.DOCKERFILE} does not exist" in capsys.readouterr().err


@pytest.mark.parametrize("previous", [None, "v0.5.0"])
def test_first_release_of_a_library_version_is_plain(repo, capsys, previous):
    if previous:
        tag(repo, previous)
    assert release.main(["validate", "0.8.7"], repo, registry(published=set())) == 0
    assert release.main(["validate", "0.8.7.1"], repo, registry(published=set())) == 1
    assert f"{SEQUENCE}{' after v0.5.0' if previous else ''} is 0.8.7, not 0.8.7.1" in (
        capsys.readouterr().err
    )


def test_app_only_release_takes_the_next_build_number(repo, capsys):
    tag(repo, "v0.8.7")
    assert release.main(["validate", "0.8.7.1"], repo, registry(published=set())) == 0
    assert release.main(["validate", "0.8.7.2"], repo, registry(published=set())) == 1
    assert f"{SEQUENCE} after v0.8.7 is 0.8.7.1, not 0.8.7.2" in capsys.readouterr().err


def test_build_number_may_skip_a_published_untagged_version(repo):
    tag(repo, "v0.8.7")
    assert release.main(["validate", "0.8.7.2"], repo, registry(published={"0.8.7.1"})) == 0


def test_build_number_passes_nine(repo):
    tag(repo, "v0.8.7.9")
    assert release.main(["validate", "0.8.7.10"], repo, registry(published=set())) == 0


def test_new_library_version_starts_plain(repo, capsys):
    tag(repo, "v0.8.7.3")
    pin(repo, "v0.8.8")
    assert release.main(["validate", "0.8.8"], repo, registry(published=set())) == 0
    assert release.main(["validate", "0.8.8.1"], repo, registry(published=set())) == 1
    assert f"{SEQUENCE} after v0.8.7.3 is 0.8.8, not 0.8.8.1" in capsys.readouterr().err
    assert release.main(["validate", "0.8.8.1"], repo, registry(published={"0.8.8"})) == 0


def test_unclear_registry_answer_refuses_a_skip(repo, capsys):
    tag(repo, "v0.8.7")

    def run(args, **_kwargs):
        if args[-1].endswith(":0.8.7.1"):
            return subprocess.CompletedProcess(args, 1, "", "denied: permission_denied")
        return registry(published=set())(args)

    assert release.main(["validate", "0.8.7.2"], repo, run) == 1
    assert f"could not check whether {release.IMAGE}:0.8.7.1 exists" in capsys.readouterr().err


def test_first_release_may_equal_the_config_version(repo):
    (repo / release.CONFIG).write_text('version: "0.8.7"\n')
    assert release.main(["validate", "0.8.7"], repo, registry()) == 0


def test_after_a_release_the_version_must_increase(repo, capsys):
    (repo / release.CONFIG).write_text('version: "0.8.7"\n')
    tag(repo, "v0.5.0")
    assert release.main(["validate", "0.8.7"], repo, registry()) == 1
    assert "0.8.7 must be greater than the version" in capsys.readouterr().err
    pin(repo, "v0.8.8")
    assert release.main(["validate", "0.8.8"], repo, registry()) == 0


def test_lower_version_is_refused(repo, capsys):
    (repo / release.CONFIG).write_text('version: "0.8.7.1"\n')
    assert release.main(["validate", "0.8.7"], repo, registry()) == 1
    assert "0.8.7 must be at least the version" in capsys.readouterr().err


def test_existing_git_tag_is_refused(repo, capsys):
    tag(repo, "v0.8.7")
    assert release.main(["validate", "0.8.7"], repo, registry()) == 1
    assert "git tag v0.8.7 already exists" in capsys.readouterr().err


def test_missing_changelog_heading_is_refused(repo, capsys):
    pin(repo, "v0.9.0")
    assert release.main(["validate", "0.9.0"], repo, registry()) == 1
    assert "has no '## [0.9.0]' heading" in capsys.readouterr().err


def test_heading_must_match_the_whole_version():
    with pytest.raises(release.ReleaseError, match="heading"):
        release.notes("## [0.8.7.10]\n\n- x\n", "0.8.7.1")


LIBRARY = "### pecron-monitor v0.8.6 → v0.8.7\n\n- [v0.8.7](https://example.com)\n"
APP = "### App\n\n- Changed.\n"


def write_section(repo, body):
    (repo / release.CHANGELOG).write_text(f"# Changelog\n\n{section('0.8.7', body)}")


@pytest.mark.parametrize(
    "body", [APP, LIBRARY, f"{LIBRARY}\n{APP}"], ids=["app", "library", "both"]
)
def test_layout_accepted(repo, body):
    write_section(repo, body)
    assert release.main(["validate", "0.8.7"], repo, registry()) == 0


@pytest.mark.parametrize(
    "body,message",
    [
        (f"{APP}\n{LIBRARY}", "at most once each, in that order"),
        (f"{APP}\n{APP}", "at most once each, in that order"),
        (LIBRARY.replace("→ v0.8.7", "→ v0.8.8"), "must end in v0.8.7"),
        ("### Fixed\n\n- x\n", "'### Fixed' is not allowed"),
        (f"{APP}\n#### x\n", "'#### x' is not allowed"),
        ("- x\n", "must start with"),
        (f"- x\n\n{APP}", "must start with"),
    ],
    ids=["order", "twice", "target", "fixed", "level-4", "no-heading", "bullet-first"],
)
def test_layout_refused(repo, capsys, body, message):
    write_section(repo, body)
    assert release.main(["validate", "0.8.7"], repo, registry()) == 1
    assert message in capsys.readouterr().err


@pytest.mark.parametrize(
    "run,message",
    [
        (registry(returncode=0), "is already published"),
        (registry(stderr="denied: permission_denied"), "could not check"),
        (registry(stderr="dial tcp: i/o timeout"), "could not check"),
    ],
    ids=["published", "denied", "network"],
)
def test_manifest_check_fails_closed(repo, capsys, run, message):
    assert release.main(["validate", "0.8.7"], repo, run) == 1
    assert message in capsys.readouterr().err
    assert release.main(["manifest-absent", "0.2.0"], repo, run) == 1
    assert message in capsys.readouterr().err


def test_missing_docker_fails_closed(repo, capsys, monkeypatch):
    monkeypatch.setenv("PATH", str(repo))  # no docker binary on it
    assert release.main(["manifest-absent", "0.2.0"], repo) == 1
    assert "docker" in capsys.readouterr().err


def test_manifest_unknown_means_absent(repo):
    run = registry(stderr="MANIFEST_UNKNOWN: manifest unknown")
    assert release.main(["manifest-absent", "0.2.0"], repo, run) == 0


def test_notes_are_one_section():
    assert release.notes(CHANGELOG, "0.2.0") == "### Added\n\n- Second.\n"
    assert release.notes(CHANGELOG, "0.1.0") == "- First.\n"


def test_empty_section_is_refused():
    with pytest.raises(release.ReleaseError, match="empty"):
        release.notes("## [1.0.0]\n\n## [0.9.0]\n\n- x\n", "1.0.0")


def test_bump_sets_version_and_adds_image_once():
    original = (ROOT / release.CONFIG).read_text()
    first = release.bump(original, "0.2.0")
    second = release.bump(first, "0.3.0")
    for text, version in ((first, "0.2.0"), (second, "0.3.0")):
        data = yaml.safe_load(text)
        assert data["version"] == version
        assert data["image"] == release.IMAGE
        assert text.count("\nimage:") == 1
    expected = yaml.safe_load(original) | {"version": "0.3.0", "image": release.IMAGE}
    assert yaml.safe_load(second) == expected


def test_the_repository_changelog_covers_the_current_version():
    version = release.config_version((ROOT / release.CONFIG).read_text())
    assert release.notes((ROOT / release.CHANGELOG).read_text(), version)


def test_the_guard_checks_the_image_the_workflow_publishes():
    """A mismatch would make every "already published" check pass silently."""
    jobs = yaml.safe_load((ROOT / ".github/workflows/release.yaml").read_text())["jobs"]
    owner = yaml.safe_load((ROOT / "repository.yaml").read_text())["url"].split("/")[-2]
    for job, publisher in (("build", "build-image"), ("manifest", "publish-multi-arch-manifest")):
        steps = jobs[job]["steps"]
        guard = next(i for i, s in enumerate(steps) if "manifest-absent" in s.get("run", ""))
        publish = next(i for i, s in enumerate(steps) if publisher in s.get("uses", ""))
        assert guard < publish, job
    inputs = steps[publish]["with"]
    prefix = inputs["registry-prefix"].replace("${{ github.repository_owner }}", owner)
    assert release.IMAGE == f"{prefix}/{inputs['image-name']}"
    assert jobs["github-release"]["needs"] == "manifest"


def write_changelog(repo, *versions):
    """Sections newest first, as in the real changelog."""
    text = "# Changelog\n\n## [Unreleased]\n\n" + "".join(section(v) for v in versions)
    (repo / release.CHANGELOG).write_text(text)


@pytest.mark.parametrize(
    "versions,tags,expected",
    [
        (["0.8.8.1", "0.8.8"], [], "0.8.8.1\n"),
        (["0.8.8.1", "0.8.8"], ["v0.8.8.1"], ""),
        (["0.4.0"], [], ""),  # lower than the config version 0.5.0
        ([], [], ""),
        (["1.0", "0.8.8"], [], ""),  # not a version: nothing, not the next section
    ],
    ids=["new", "tagged", "lower", "unreleased-only", "invalid"],
)
def test_pending(repo, capsys, versions, tags, expected):
    write_changelog(repo, *versions)
    for name in tags:
        tag(repo, name)
    assert release.main(["pending"], repo) == 0
    assert capsys.readouterr().out == expected


def test_pending_skips_unreleased_in_any_case(repo, capsys):
    write_changelog(repo, "0.8.8")
    path = repo / release.CHANGELOG
    path.write_text(path.read_text().replace("## [Unreleased]", "## UNRELEASED"))
    assert release.main(["pending"], repo) == 0
    assert capsys.readouterr().out == "0.8.8\n"


def test_pending_fails_on_a_broken_config(repo, capsys):
    (repo / release.CONFIG).write_text("name: x\n")
    assert release.main(["pending"], repo) == 1
    assert "::error::no version line" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["validate"],
        ["manifest-absent"],
        ["notes"],
        ["bump"],
        ["publish", "1.0.0"],
        ["pending", "0.8.7"],
    ],
)
def test_usage(argv):
    assert release.main(argv) == 2
