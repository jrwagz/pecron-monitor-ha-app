# Changelog

All notable changes to this app are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.0] - 2026-11-30

### Changed

- pecron-monitor updated from v0.8.4 to
  [v0.8.5](https://github.com/attractify-logan/pecron-monitor/releases/tag/v0.8.5).
- Renewing the cloud login (about every 2 hours) refreshes only the token and
  reconnects to the cloud. Devices are no longer discovered and local
  connections no longer set up again. If a local connection could not be set up
  at startup, restart the app.
- Documentation updated for pecron-monitor v0.8.5.

### Fixed

- No more false `OFFLINE` warnings for units that are online. If the status is
  unavailable, the log shows an `online status unknown` message instead.

## [0.2.0] - 2026-11-29

### Changed

- The app now runs on Python 3.15 (Home Assistant base image
  `3.15-alpine3.24-2026.11.1`), up from Python 3.14.
- PyYAML updated from 6.0.3 to 6.0.4.
- Documentation: reporting cadence measured with the app on Home Assistant,
  which entities keep their IDs or are missing after moving from the old app,
  and help with the `OFFLINE` warning and setup file errors.

### Fixed

- A setup file that is nested too deeply or holds a malformed value is reported
  as a setup file error instead of an unexpected error, which could print part
  of the file in the log.

## [0.1.0] - 2026-11-25

### Added

- First release, wrapping
  [pecron-monitor](https://github.com/attractify-logan/pecron-monitor) v0.8.4.
- Several devices in one app, published to Home Assistant as MQTT discovery
  entities.
- Connection modes Automatic, Local only, Cloud only and Cloud REST only.
- MQTT broker settings taken from Home Assistant, with manual overrides.
- Import of each device's `tsl_cache` from a `pecron-monitor --setup` file.
- A custom AppArmor profile.
- Signed images for `amd64` and `aarch64`.
