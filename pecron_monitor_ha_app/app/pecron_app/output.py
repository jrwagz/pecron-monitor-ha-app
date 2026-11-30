"""App and library output: one line format, level threshold, redaction."""

from __future__ import annotations

import logging
import re
import sys
import time
from typing import TextIO

# Option log_level -> lowest Python level shown. "notice" has no Python
# equivalent: library lines then behave as at "warning".
THRESHOLDS = {
    "trace": logging.DEBUG,
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "notice": logging.WARNING,
    "warning": logging.WARNING,
    "error": logging.ERROR,
    "fatal": logging.CRITICAL,
}
LIBRARY_LINE = re.compile(r"^\d\d:\d\d:\d\d (DEBUG|INFO|WARNING|ERROR|CRITICAL) (.*)$")


class Output:
    """Writes app and library lines in one format, redacted and level-filtered."""

    def __init__(self, log_level: str = "info", stream: TextIO | None = None):
        self.threshold = THRESHOLDS.get(log_level, logging.INFO)
        self.stream = stream or sys.stdout
        self.secrets: list[str] = []
        self._show_unlevelled = True  # decision of the previous library line

    def add_secrets(self, *values: str | None) -> None:
        # Also the trimmed form: validate() trims email and auth keys before the
        # library sees (and may log) them.
        new = {form for v in values if v for form in (v, v.strip()) if form} | set(self.secrets)
        # Longest first, so a secret containing another is replaced whole.
        self.secrets = sorted(new, key=len, reverse=True)

    def redact(self, text: str) -> str:
        for secret in self.secrets:
            text = text.replace(secret, "***")
        return text

    def _write(self, line: str) -> None:
        self.stream.write(self.redact(line) + "\n")
        self.stream.flush()

    def log(self, level: int, message: str, always: bool = False) -> None:
        if always or level >= self.threshold:
            stamp = time.strftime("%H:%M:%S")
            self._write(f"{stamp} {logging.getLevelName(level)} {message}")

    def info(self, message: str) -> None:
        self.log(logging.INFO, message)

    def warning(self, message: str, always: bool = False) -> None:
        self.log(logging.WARNING, message, always)

    def error(self, message: str) -> None:
        self.log(logging.ERROR, message, always=True)

    def new_child(self) -> None:
        """Unlevelled lines before a new child's first levelled line are shown."""
        self._show_unlevelled = True

    def library(self, line: str) -> None:
        match = LIBRARY_LINE.match(line)
        if match:
            self._show_unlevelled = logging.getLevelName(match[1]) >= self.threshold
        if self._show_unlevelled:
            self._write(line)


class _OutputHandler(logging.Handler):
    """Routes the package's ``logging`` calls (e.g. in broker) through Output."""

    def __init__(self, output: Output):
        super().__init__()
        self.output = output

    def emit(self, record: logging.LogRecord) -> None:
        self.output.log(record.levelno, record.getMessage())


def attach_logging(output: Output) -> None:
    logger = logging.getLogger("pecron_app")
    logger.handlers[:] = [_OutputHandler(output)]
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
