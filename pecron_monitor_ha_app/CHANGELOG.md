# Changelog

All notable changes to this app are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions are the
bundled pecron-monitor version `X.Y.Z`, with `.N` added for app-only releases.
In each release, library (pecron-monitor) changes are listed first, then app
changes. Releases up to 0.5.0 used an independent version.

## [Unreleased]

## [0.8.9] - 2026-12-15

### pecron-monitor v0.8.8 → v0.8.9

- [pecron-monitor v0.8.9](https://github.com/attractify-logan/pecron-monitor/releases/tag/v0.8.9).
- Fixed: **F5000LFP local reads:** If a poll returns no data, the monitor tries one fresh TCP session. When a device sends battery current but no overall status code, `--status` now shows the inferred battery direction instead of `Unknown (-1)`. A reported device status still takes precedence. Thanks to `@SxthGear` (attractify-logan/pecron-monitor#129).
- Added: **Local TCP diagnostics:** Empty reads now report timing, consecutive failures and response details. Recovery is logged per device. Use `-v` to see individual attempts, connection loss and reconnects without dumping response values. Thanks to `@jrwagz` (attractify-logan/pecron-monitor#130).

## [0.8.8] - 2026-12-12

### pecron-monitor v0.8.7 → v0.8.8

- [pecron-monitor v0.8.8](https://github.com/attractify-logan/pecron-monitor/releases/tag/v0.8.8).
- Fixed: **F3000LFP controls no longer report successful writes as failures.** Since v0.8.6, the station could apply a setting even though the monitor reported failure. Local TCP and Bluetooth LE now decrypt encrypted write replies and still accept plain replies from other models. Thanks to `@mbilykov` for reporting this (attractify-logan/pecron-monitor#125, attractify-logan/pecron-monitor#126).
- Fixed: **Invalid control writes are blocked before sending.** When the device metadata provides constraints, the monitor rejects writes to read-only controls, unsupported options, and numbers outside the allowed range. This protects against devices that acknowledge invalid writes as successful (attractify-logan/pecron-monitor#127).

## [0.8.7] - 2026-12-04

### App

- The app version now follows the bundled pecron-monitor version: `0.8.7`
  is pecron-monitor v0.8.7. App-only releases add a build number, such as
  `0.8.7.1`. Nothing else changed since 0.5.0.

## [0.5.0] - 2026-12-04

### Changed

- pecron-monitor updated from v0.8.6 to
  [v0.8.7](https://github.com/attractify-logan/pecron-monitor/releases/tag/v0.8.7).
- Documentation updated for pecron-monitor v0.8.7.

### Fixed

- Local connections: with a poll interval under 25 seconds, the app now keeps
  the connection to each unit open between polls and reconnects once if the
  unit drops it. This stops the regular `Connection closed` failures on fast
  polling. With 25 seconds or more, the connection still closes after each
  poll.

## [0.4.0] - 2026-12-01

### Changed

- pecron-monitor updated from v0.8.5 to
  [v0.8.6](https://github.com/attractify-logan/pecron-monitor/releases/tag/v0.8.6).
- Status log lines now name the device, for example
  `[F1000LFP (AABBCCDDEEFF)]`. The device key is not redacted, so remove it
  before sharing a log.
- A failed local connection, or an empty read from a unit, is logged at
  `warning` instead of `debug`. Expect more warnings in Local only mode when a
  unit is unreachable.
- Documentation updated for pecron-monitor v0.8.6.

### Fixed

- E1000LFP: the **AC Charging Power Setting** select now offers the unit's real four
  steps (25%, 50%, 75%, 100%) instead of the 10% steps of another model.
  Automations that select other values, such as 10% or 60%, no longer match
  and must be updated. An invalid value is logged and ignored.
- With several units on the local network, they are now polled at the same
  time and each polling cycle is paced correctly, so cycles are shorter and
  steadier.
- Control changes over the local network and Bluetooth are now encoded
  correctly. The app waits up to 8 seconds for the unit to confirm a change and
  reports it as failed if the unit rejects it or does not answer.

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
