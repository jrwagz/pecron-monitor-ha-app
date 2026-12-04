# Releasing

The [Release workflow](.github/workflows/release.yaml) builds and signs the
images, tags the commit, publishes a GitHub release and opens a pull request.
**Users get the release when that pull request is merged**, not before: Home
Assistant requires the image to exist before `version` changes on `main`.

A published version never changes. To fix a release, publish a new version.

## One-time setup

- In the repository settings, under *Actions > General*, enable
  **Allow GitHub Actions to create and approve pull requests**.
- Protect `main` so that only changes the maintainer made or approved reach it.
  Workflows with write access could otherwise push to `main` and start a
  release. [`.github/CODEOWNERS`](.github/CODEOWNERS) makes the maintainer the
  owner of every file (a bot cannot be a code owner), and the `main` ruleset
  (id 28055561) requires a code owner's approval. A workflow's approval does
  not count. The maintainer, a repository admin, merges their own pull
  requests through the ruleset's pull-request-only bypass, and cannot push to
  `main` directly. `PUT` replaces the whole rule list, so it repeats the two
  existing rules:

  ```bash
  gh api -X PUT repos/jrwagz/pecron-monitor-ha-app/rulesets/28055561 --input - <<'EOF'
  {
    "rules": [
      {"type": "deletion"},
      {"type": "non_fast_forward"},
      {"type": "pull_request", "parameters": {
        "required_approving_review_count": 1,
        "require_code_owner_review": true,
        "dismiss_stale_reviews_on_push": true,
        "require_last_push_approval": false,
        "required_review_thread_resolution": false
      }}
    ],
    "bypass_actors": [
      {"actor_type": "RepositoryRole", "actor_id": 5, "bypass_mode": "pull_request"}
    ]
  }
  EOF
  ```

  `require_last_push_approval` stays off so that the maintainer can approve an
  update pull request after editing it.
- Before merging the **first** release pull request, make the container
  packages public (*Profile > Packages > package > Package settings > Change
  visibility*): `pecron-monitor-ha-app`, `amd64-pecron-monitor-ha-app` and
  `aarch64-pecron-monitor-ha-app`. While they are private, installs fail.

## Version numbers

Below, `VERSION` is the app version: `X.Y.Z` or `X.Y.Z.N`.

- `X.Y.Z` is the pecron-monitor version the release ships (`ARG
  PECRON_MONITOR_VERSION` in
  [`pecron_monitor_ha_app/Dockerfile`](pecron_monitor_ha_app/Dockerfile),
  without the `v`).
- The first release of a pecron-monitor version is plain `X.Y.Z`.
- Later releases on the same pecron-monitor version change only the app. They
  add a build number `N`: `X.Y.Z.1`, `X.Y.Z.2`, and so on, with no upper limit,
  no leading zeros and never `.0`.
- **Sequence:** the next version follows the highest `v*` git tag. If that tag
  has the same `X.Y.Z`, the next version is its `N + 1` (plain `X.Y.Z` counts
  as `N` = 0). Otherwise, and before the first tag, it is plain `X.Y.Z`. A
  version may skip build numbers only if every skipped version is already
  published in the registry, which happens when a release failed after
  publishing its image but before tagging (see
  [Recovering from a failed release](#recovering-from-a-failed-release)).
- `X.Y.Z-N` is not used: Home Assistant ranks `0.8.7-1` **below** `0.8.7`, so
  users would not be offered the update. Home Assistant orders `0.8.7` <
  `0.8.7.1` < `0.8.7.10` < `0.8.8`.
- `X.Y.Z.N` is not SemVer, but it is a valid image tag and git tag.
- Releases up to 0.5.0 used an independent version.

Do not write four-part versions such as `0.8.7.1` in `README.md`,
`pecron_monitor_ha_app/README.md` or `DOCS.md`: `tests/test_docs.py` reads them
as IP addresses.

### Changelog layout

Each `## [VERSION] - YYYY-MM-DD` section in
[`pecron_monitor_ha_app/CHANGELOG.md`](pecron_monitor_ha_app/CHANGELOG.md) has
up to two headings, in this order, each followed by a flat bullet list. Nothing
comes before the first heading.

1. `### pecron-monitor vA.B.C → vX.Y.Z`, when the pecron-monitor version
   changed (`vA.B.C` is the previous pin, `vX.Y.Z` the new one). The first bullet
   links the upstream release
   (`https://github.com/attractify-logan/pecron-monitor/releases/tag/vX.Y.Z`);
   the other bullets describe what users notice from the library change. A
   pecron-monitor update always has this section.
2. `### App`: changes to this repository's code, configuration, documentation
   and image.

Leave out a heading with nothing under it, such as the pecron-monitor heading in
an app-only `X.Y.Z.N` release. Bullets may start with `Fixed:`, `Changed:`,
`Added:` or `Removed:` where that helps. No other headings, and no `####`
subsections. The release workflow refuses any other layout.

```markdown
## [0.8.8] - 2027-01-15

### pecron-monitor v0.8.7 → v0.8.8

- [pecron-monitor v0.8.8](https://github.com/attractify-logan/pecron-monitor/releases/tag/v0.8.8).
- Fixed: what users notice from an upstream fix.

### App

- Added: what users notice from an app change.
```

## Steps

1. Add a `## [X.Y.Z]` or `## [X.Y.Z.N]` section to the top of
   [`pecron_monitor_ha_app/CHANGELOG.md`](pecron_monitor_ha_app/CHANGELOG.md),
   below `## [Unreleased]`, in a pull request. Leave `version` in `config.yaml`
   alone. For a pecron-monitor update, the
   [update pull request](#pecron-monitor-updates) already holds the section:
   edit its `### pecron-monitor` part to describe what users notice, and add an
   `### App` part if needed.

   **Merging it starts the release.** The
   [Auto release workflow](.github/workflows/auto-release.yaml) runs on every
   push to `main` that changes the changelog. It starts the Release workflow
   for the top version section, unless that version is already tagged or is
   not newer than `version` in `config.yaml`. Its log says either
   `Started the release of VERSION.` or `Nothing to release.`
2. The Release workflow can also be started by hand from `main`: *Actions >
   Release > Run workflow*, or
   `gh workflow run release.yaml --ref main -f version=0.8.7`. Do this to retry
   after a failure, or when the automatic start did not happen.

   It stops before building unless the version:

   - is `X.Y.Z` or `X.Y.Z.N` ([Version numbers](#version-numbers));
   - has the `X.Y.Z` of the pecron-monitor version in the Dockerfile;
   - has no git tag yet, and is greater than `version` in `config.yaml` (or
     equal to it while no `v*` git tag exists);
   - is the next version in the sequence, or skips only published versions;
   - has a changelog section in the [layout](#changelog-layout) above;
   - is not already published.

   It then runs the CI checks, including the smoke test, before it pushes
   anything.
3. Review the pull request "Release VERSION to users". It sets `version` and, the
   first time, `image`. Add `breaking_versions` now if needed (see below). The
   Release workflow starts CI on its branch.
4. Merge it. Home Assistant offers the update to users.

Two side effects of the automatic start:

- While the top version section is untagged, for example after a failed
  release, any later push to `main` that changes the changelog starts that
  release again.
- A changelog change merged while that version's release is still running
  queues a second run. Its `validate` job fails, because the tag exists or the
  image is published. That failed run is harmless.

## pecron-monitor updates

The [pecron-monitor update workflow](.github/workflows/library-update.yaml)
checks the [upstream releases](https://github.com/attractify-logan/pecron-monitor/releases)
every hour. When there is a release newer than the Dockerfile pin, it opens a
pull request from the branch `pecron-monitor/vX.Y.Z`. That pull request updates
`ARG PECRON_MONITOR_VERSION` and `ARG PECRON_MONITOR_SHA`, and adds a
`## [X.Y.Z]` changelog section generated from the upstream release notes of
every release since the previous pin. The generated text is a starting point:
edit it to describe what users notice before merging. Merging it starts the
release (see [Steps](#steps)).

- To check now instead of waiting: `gh workflow run library-update.yaml`.
- When a newer upstream release appears, its pull request supersedes the open
  one. The old pull request is closed, unless it has commits from someone other
  than the workflow; then it only gets a comment.
- A closed update pull request is not offered again. Reopen it to take that
  version.
- If an open update pull request has no checks, start them:
  `gh workflow run ci.yaml --ref pecron-monitor/vX.Y.Z`.
- GitHub may disable scheduled workflows in a public repository after 60 days
  without repository activity, and emails before it does. Re-enable the
  workflow under *Actions*.

## `breaking_versions`

Add the version to `breaking_versions` in `config.yaml`, in the release pull
request, when users must act or check something before updating: an option was
renamed, removed or became required, entity IDs or MQTT topics changed, stored
state is not carried over, or a pecron-monitor update changes how devices
behave. Home Assistant then does not update the app across that version
automatically. Describe the action to take in the changelog.

```yaml
breaking_versions:
  - "VERSION"
```

## Changes to `config.yaml` are visible before a release

Home Assistant reads `config.yaml` from `main`. Once a release has set `image`,
a schema or option change merged to `main` is visible to **new installs**
immediately, while they still get the previous image. Release soon after
merging such a change.

## Testing a local copy on Home Assistant

1. With the **Terminal & SSH** app (10.5.0 or later), copy the
   `pecron_monitor_ha_app` folder into `/local_apps/`.
2. If `config.yaml` in the copy has an `image` line, comment it out. Otherwise
   the published image is pulled instead of building your copy.
3. In **Settings > Apps > Install app**, open the menu, choose **Check for
   updates**, then install the local app. Stop any other installed copy of the
   app first: they use the same MQTT client id.

The local install has its own app config folder,
`/app_configs/local_pecron_monitor_ha_app`.

After changing code, use **Rebuild** on the app's page. Rebuild does **not**
reload the AppArmor profile: after changing `apparmor.txt`, also change
`version` in the copy's `config.yaml`, check for updates and update the app.

## Recovering from a failed release

Nothing reaches users until the pull request is merged.

### Failure before the manifest is published

Fix the cause, then run the workflow again with the same version. Per-arch
tags from the failed attempt are overwritten.

### Failure after the manifest is published

A new run, and re-running the build or manifest jobs, are refused because
`ghcr.io/jrwagz/pecron-monitor-ha-app:VERSION` exists. If in doubt, release the
next build number instead. Otherwise finish by hand, from the step that failed.

- **Tag and GitHub release, or pull request job failed:** fix the cause and use
  **Re-run failed jobs**. If that fails because a step already half happened, use
  the commands below.
- **Manifest signing failed:** the later jobs did not run. Releasing the next
  build number is preferred. To sign by hand instead, install
  [Cosign](https://docs.sigstore.dev/cosign/system_config/installation/) and
  log in to `ghcr.io` with a token that has `write:packages`. Keyless signing
  records **your own identity, including your email address, in a public
  transparency log**, not the workflow's identity.

  ```bash
  image=ghcr.io/jrwagz/pecron-monitor-ha-app
  digest=$(docker buildx imagetools inspect "$image:VERSION" --format '{{.Manifest.Digest}}')
  cosign sign "$image@$digest"
  ```

  Then do the following steps.
- **Git tag and GitHub release** (use the commit the workflow ran on; skip the
  command if the release exists):

  ```bash
  python3 .github/scripts/release.py notes VERSION > /tmp/notes.md
  gh release create vVERSION --target <commit-sha> --title vVERSION --notes-file /tmp/notes.md --latest
  ```

- **Pull request.** If the branch `release/vVERSION` was already pushed, only the
  last command is needed:

  ```bash
  git fetch origin
  git switch -c release/vVERSION origin/main
  python3 .github/scripts/release.py bump VERSION
  git commit -m "Release VERSION to users" pecron_monitor_ha_app/config.yaml
  git push origin release/vVERSION
  gh pr create --base main --head release/vVERSION --title "Release VERSION to users" --body "Merging this releases VERSION to users."
  ```

### Skipping a version that was never tagged

When the next build number is released instead of a version whose image was
published but never tagged, that version gets no GitHub release. Copy the
headings and bullets of its changelog section into the new version's section
(merging them under the same headings), so the GitHub release does not lose its
pecron-monitor notes.
