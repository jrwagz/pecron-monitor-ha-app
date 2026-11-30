"""Check the configuration and run pecron-monitor under supervision.

``check`` runs once per container start (s6 oneshot) and reports every error
and warning. ``run`` (s6 longrun) regenerates the library config, starts
``pecron-monitor`` as a child, relays its output redacted and level-filtered,
and restarts it with increasing delays until asked to stop.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
import traceback
from collections.abc import Mapping, Sequence
from importlib import metadata
from typing import TextIO

from . import config as cfg
from .broker import MqttUnavailable, resolve_mqtt
from .config import ConfigError, normalize_device_key
from .output import LIBRARY_LINE, Output, attach_logging
from .tsl import load_tsl

OPTIONS_PATH = "/data/options.json"
SETUP_PATH = "/config/" + cfg.SETUP_FILE_NAME
STATE_FILES = {
    "PECRON_STATE_PATH": "/data/pecron-restore.json",
    "PECRON_ENERGY_STATE_PATH": "/data/pecron-energy.json",
    "PECRON_RULE_STATE_PATH": "/data/pecron-rules.json",
}

DELAYS = (5, 10, 20, 40, 80, 160, 300)
RESET_AFTER = 600  # a child that ran this long starts the delays over
STOP_GRACE = 10  # seconds the child gets after SIGTERM before SIGKILL

READY_MARKER = "Published Home Assistant discovery configs"
LOGIN_REJECTED_MARKER = "Login failed (code"


def _secrets(options: dict, environ: Mapping[str, str]) -> list[str | None]:
    account = options.get("account") or {}
    devices = options.get("devices") or []
    return [
        account.get("email"),
        account.get("password"),
        (options.get("mqtt") or {}).get("password"),
        environ.get("SUPERVISOR_TOKEN"),
        *(d.get("auth_key") for d in devices if isinstance(d, dict)),
    ]


def _device_label(device: dict) -> str:
    return f"{device.get('model', '?')} ({normalize_device_key(device.get('device_key', ''))})"


def _open(options_path: str, environ: Mapping[str, str], stream: TextIO | None):
    """Load the options and set up output at their log level; None if unreadable."""
    try:
        options = cfg.load_options(options_path)
    except (OSError, ValueError, ConfigError) as e:
        Output(stream=stream).error(f"Cannot read the app options ({type(e).__name__}).")
        return None
    output = Output(options.get("log_level", "info"), stream)
    output.add_secrets(*_secrets(options, environ))
    attach_logging(output)
    return output, options


def _validate(options: dict, setup_path: str) -> tuple[dict | None, list[str], list[str]]:
    """Load the setup file and validate; return (tsl or None, warnings, errors).

    File errors come first.
    """
    try:
        tsl, errors = load_tsl(setup_path), []
    except ConfigError as e:
        tsl, errors = None, e.errors
    try:
        return tsl, cfg.validate(options, tsl), errors
    except ConfigError as e:
        return tsl, e.warnings, errors + e.errors


def _report_errors(output: Output, errors: Sequence[str]) -> None:
    output.error("The configuration is invalid. Fix the following and restart the app:")
    for message in errors:
        output.error(f"- {message}")


def check(
    options_path: str = OPTIONS_PATH,
    setup_path: str = SETUP_PATH,
    environ: Mapping[str, str] = os.environ,
    stream: TextIO | None = None,
) -> int:
    """Validate everything once and print all errors and warnings. Returns the exit code."""
    opened = _open(options_path, environ, stream)
    if opened is None:
        return 1
    output, options = opened
    try:
        return _check(output, options, setup_path)
    except Exception:
        _report_crash(output)
        return 1


def _report_crash(output: Output) -> None:
    output.error("Unexpected error:")
    for line in traceback.format_exc().splitlines():
        output.error(line)


def _check(output: Output, options: dict, setup_path: str) -> int:
    tsl, warnings, errors = _validate(options, setup_path)
    for message in warnings:
        output.warning(message)
    if errors:
        _report_errors(output, errors)
        return 1

    for device in options["devices"]:
        props = (tsl or {}).get(device["device_key"].lower())
        label = _device_label(device)
        if props:
            output.info(f"{label}: TSL from the setup file, {len(props)} properties")
        else:
            output.info(f"{label}: no TSL in the setup file")
    return 0


class Runner:
    """Supervises one pecron-monitor child at a time."""

    def __init__(
        self,
        options_path: str = OPTIONS_PATH,
        setup_path: str = SETUP_PATH,
        config_path: str = cfg.LIBRARY_CONFIG_PATH,
        command: Sequence[str] = ("pecron-monitor",),
        environ: Mapping[str, str] = os.environ,
        stream: TextIO | None = None,
        delays: Sequence[float] = DELAYS,
        reset_after: float = RESET_AFTER,
        stop_grace: float = STOP_GRACE,
    ):
        self.options_path = options_path
        self.setup_path = setup_path
        self.config_path = config_path
        self.command = list(command)
        self.environ = dict(environ)
        self.delays = delays
        self.reset_after = reset_after
        self.stop_grace = stop_grace
        self.output = Output(stream=stream)
        self.stopping = threading.Event()
        # Read by the signal handler: no lock, it could interrupt its holder.
        self._child: subprocess.Popen | None = None
        self._bannered = False  # version banner: once per container start

    # --- signals ---------------------------------------------------------

    def stop(self, *_args) -> None:
        """Signal handler: stop the child (SIGTERM, SIGKILL after the grace) and exit.

        Runs on a thread: Event.set() takes a lock the interrupted main thread
        may be holding inside Event.wait().
        """
        threading.Thread(target=self._stop, daemon=True).start()

    def _stop(self) -> None:
        self.stopping.set()
        child = self._child
        if child is not None and child.poll() is None:
            child.terminate()
            timer = threading.Timer(self.stop_grace, self._kill, args=(child,))
            timer.daemon = True
            timer.start()

    @staticmethod
    def _kill(child: subprocess.Popen) -> None:
        if child.poll() is None:
            child.kill()

    # --- main loop -------------------------------------------------------

    def _prepare(self) -> tuple[dict, list[str]]:
        """Load, validate, resolve the broker, write the library config."""
        options = cfg.load_options(self.options_path)
        self.output.add_secrets(*_secrets(options, self.environ))
        # pecron-check already printed the warnings.
        tsl, _, errors = _validate(options, self.setup_path)
        if errors:
            raise ConfigError(errors)
        if not self._bannered:
            self._banner(options)
            self._bannered = True
        mqtt = resolve_mqtt(options, self.environ)
        self.output.add_secrets(mqtt.password)
        try:
            cfg.write_config(cfg.build_library_config(options, mqtt, tsl), self.config_path)
        except RecursionError:
            # Writing YAML recurses deeper than reading it: only tsl_cache can be that deep.
            raise ConfigError(
                [
                    f"Setup file {cfg.setup_file_location()}: a tsl_cache is nested too deeply "
                    "to be written to the library config."
                ]
            ) from None
        return options, cfg.library_args(options, self.config_path)

    def _banner(self, options: dict) -> None:
        try:
            library = metadata.version("pecron-monitor")
        except metadata.PackageNotFoundError:
            library = "unknown"
        app = self.environ.get("PECRON_APP_VERSION", "dev")
        devices = ", ".join(_device_label(d) for d in options["devices"])
        self.output.info(f"Pecron Monitor HA App {app}, pecron-monitor {library}")
        self.output.info(f"Connection mode: {options['connection_mode']}; devices: {devices}")

    def _start_child(self, args: list[str]) -> subprocess.Popen:
        env = {**self.environ, "PYTHONUNBUFFERED": "1", **STATE_FILES}
        self._child = subprocess.Popen(
            [*self.command, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            env=env,
        )
        if self.stopping.is_set():  # a signal arrived before _child was set
            self._stop()
        return self._child

    def _relay(self, child: subprocess.Popen, options: dict) -> str | None:
        """Relay child output until EOF; return its last error line (redacted)."""
        last_error = None
        in_traceback = False
        ready = False
        self.output.new_child()
        assert child.stdout is not None
        for raw in child.stdout:
            line = raw.rstrip("\n")
            match = LIBRARY_LINE.match(line)
            if match:
                in_traceback = False
                if match[1] in ("ERROR", "CRITICAL"):
                    last_error = match[2]
            elif line.startswith("Traceback (most recent call last)"):
                in_traceback = True
            elif in_traceback and line and not line[0].isspace():
                last_error = line  # the exception line ends the traceback
                in_traceback = False
            self.output.library(line)
            if not ready and READY_MARKER in line:
                ready = True
                names = ", ".join(f"Pecron {_device_label(d)}" for d in options["devices"])
                self.output.info(
                    "Ready: entities are under Settings > Devices & services > MQTT, on devices "
                    f"named {names}. Values appear once each device responds."
                )
        child.wait()
        return self.output.redact(last_error) if last_error else None

    def run(self) -> int:
        opened = _open(self.options_path, self.environ, self.output.stream)
        if opened is None:
            return 1
        self.output = opened[0]
        try:
            return self._loop()
        except Exception:
            _report_crash(self.output)
            return 1

    def _loop(self) -> int:
        step = 0  # index into the delays
        retry = 0  # retries since the last reset, for the log
        while not self.stopping.is_set():
            ran_for = 0.0
            try:
                options, args = self._prepare()
            except ConfigError as e:
                _report_errors(self.output, e.errors)
                return 1
            except MqttUnavailable as e:
                cause = str(e)
                login_rejected = False
            else:
                if self.stopping.is_set():
                    break
                started = time.monotonic()
                child = self._start_child(args)
                last_error = self._relay(child, options)
                ran_for = time.monotonic() - started
                code = child.returncode
                cause = (
                    f"pecron-monitor was killed by signal {-code}"
                    if code < 0
                    else f"pecron-monitor exited with code {code}"
                )
                if last_error:
                    cause += f"; last error: {last_error}"
                login_rejected = bool(last_error and LOGIN_REJECTED_MARKER in last_error)
                if login_rejected:
                    cause += (
                        ". The Pecron login was rejected: check Email, Password and Region "
                        "under Pecron account."
                    )

            if self.stopping.is_set():
                break
            if ran_for >= self.reset_after:
                step = retry = 0
            if login_rejected:  # retrying soon cannot help
                step = len(self.delays) - 1
            delay = self.delays[min(step, len(self.delays) - 1)]
            step += 1
            retry += 1
            self.output.warning(cause, always=True)
            self.output.warning(f"Retry {retry} in {delay:g} s", always=True)
            if self.stopping.wait(delay):
                break
        return 0


def run() -> int:
    runner = Runner()
    signal.signal(signal.SIGTERM, runner.stop)
    signal.signal(signal.SIGINT, runner.stop)
    return runner.run()
