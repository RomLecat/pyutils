"""Logging setup for applications and libraries.

This module attaches one handler to the root logger. All named loggers
propagate their records to that handler. Log collectors read the records
from stdout, as JSON lines or as colored console lines.
"""
import json
import logging
import os
import sys
import threading
from datetime import datetime, timezone


# TRACE writes more records than DEBUG. Use it for high volume records.
TRACE = 5

# The handler carries this name. setup_logging uses the name to find the
# handler again and to stay idempotent across re-imports.
HANDLER_NAME = 'pyutils'

DEFAULT_LEVEL = logging.INFO

# Level names that the LOG_LEVEL variable accepts.
LEVEL_NAMES = {
    'TRACE': TRACE,
    'DEBUG': logging.DEBUG,
    'INFO': logging.INFO,
    'WARNING': logging.WARNING,
    'ERROR': logging.ERROR,
    'CRITICAL': logging.CRITICAL,
}

# Values that count as true in a boolean environment variable.
TRUE_VALUES = ('true', '1', 't')

# Attributes that the logging module puts on every record. The JSON
# formatter removes this set to find the extra attributes.
STANDARD_ATTRS = frozenset((
    'args', 'asctime', 'created', 'exc_info', 'exc_text', 'filename',
    'funcName', 'levelname', 'levelno', 'lineno', 'message', 'module',
    'msecs', 'msg', 'name', 'pathname', 'process', 'processName',
    'relativeCreated', 'stack_info', 'taskName', 'thread', 'threadName',
))

# Fields that the JSON formatter writes itself. An extra attribute with
# one of these names does not go into the output.
CORE_FIELDS = frozenset((
    'timestamp', 'level', 'logger', 'message', 'exception', 'stack',
))

# True after the root logger gets its handler. This flag is only a fast
# path. The presence of the handler on the root logger is the truth.
_configured = False

# Two threads can call setup_logging at the same time. The lock keeps
# the number of handlers at one.
_lock = threading.Lock()


def _install_trace():
    """Register the TRACE level and add Logger.trace()."""
    logging.addLevelName(TRACE, 'TRACE')

    if not hasattr(logging.Logger, 'trace'):
        def trace(self, msg, *args, **kwargs):
            if self.isEnabledFor(TRACE):
                self._log(TRACE, msg, args, **kwargs)

        logging.Logger.trace = trace


# Install the level at import. Logger.trace() and the TRACE name then
# work before the first setup_logging call.
_install_trace()


def _level_from_env():
    """Read the wanted level from the environment.

    LOG_LEVEL has priority. An invalid LOG_LEVEL is ignored: the
    function then reads the DEBUG variable. A true DEBUG variable
    selects the DEBUG level. The default is INFO.
    """
    name = os.environ.get('LOG_LEVEL', '').strip().upper()
    if name in LEVEL_NAMES:
        return LEVEL_NAMES[name]

    if os.environ.get('DEBUG', '').strip().lower() in TRUE_VALUES:
        return logging.DEBUG

    return DEFAULT_LEVEL


def _formatter_from_env():
    """Select the formatter from the environment.

    LOG_FORMAT accepts json or console. Any other value selects the
    automatic mode: console on a terminal, JSON everywhere else.
    """
    wanted = os.environ.get('LOG_FORMAT', '').strip().lower()

    if wanted == 'json':
        return JsonFormatter()
    if wanted == 'console':
        return ConsoleFormatter()

    if sys.stdout.isatty():
        return ConsoleFormatter()

    return JsonFormatter()


def _root_handler():
    """Return the handler of this module on the root logger, or None."""
    for handler in logging.root.handlers:
        if getattr(handler, 'name', None) == HANDLER_NAME:
            return handler

    return None


class JsonFormatter(logging.Formatter):
    """Write one JSON object per record, on one line.

    json.dumps escapes the newlines of a traceback. A record with an
    exception stays on one line.
    """

    def format(self, record):
        payload = {
            'timestamp': self._timestamp(record),
            'level': record.levelname,
            'logger': record.name,
            'message': record.getMessage(),
        }

        # exc_info is a tuple of None values when the caller asks for an
        # exception but no exception is active. Such a tuple is true, so
        # the type gets the test.
        if record.exc_info and record.exc_info[0] is not None:
            payload['exception'] = self.formatException(record.exc_info)
        if record.stack_info:
            payload['stack'] = self.formatStack(record.stack_info).rstrip('\n')

        for key, value in record.__dict__.items():
            if key not in STANDARD_ATTRS and key not in CORE_FIELDS:
                payload[key] = value

        return self._dumps(payload)

    @staticmethod
    def _dumps(payload):
        """Write the payload as JSON. Always give a result.

        A value that json cannot write, such as a circular reference or
        an object with a bad __str__, must not remove the record. The
        second try keeps the fields of the formatter and writes each
        extra field with repr(). The last try keeps only the fields of
        the formatter.
        """
        try:
            return json.dumps(
                payload,
                ensure_ascii=True,
                separators=(',', ':'),
                default=str,
            )
        except Exception:
            safe = {}
            for key, value in payload.items():
                if key in CORE_FIELDS:
                    safe[key] = value
                    continue
                try:
                    safe[key] = repr(value)
                except Exception:
                    safe[key] = '<unprintable>'
            try:
                return json.dumps(
                    safe,
                    ensure_ascii=True,
                    separators=(',', ':'),
                )
            except Exception:
                core = {
                    key: value
                    for key, value in payload.items()
                    if key in CORE_FIELDS
                }
                return json.dumps(
                    core,
                    ensure_ascii=True,
                    separators=(',', ':'),
                )

    @staticmethod
    def _timestamp(record):
        """Return the record time as ISO 8601 UTC with milliseconds."""
        moment = datetime.fromtimestamp(record.created, tz=timezone.utc)
        return '{}.{:03d}Z'.format(
            moment.strftime('%Y-%m-%dT%H:%M:%S'),
            moment.microsecond // 1000,
        )


class ConsoleFormatter(logging.Formatter):
    """Write one human readable line per record.

    The formatter adds ANSI colors only on a terminal. A redirected
    stream gets plain text.
    """

    GREY = '\x1b[38;20m'
    YELLOW = '\x1b[33;20m'
    RED = '\x1b[31;20m'
    BOLD_RED = '\x1b[31;1m'
    RESET = '\x1b[0m'

    COLORS = {
        TRACE: GREY,
        logging.DEBUG: GREY,
        logging.INFO: '',
        logging.WARNING: YELLOW,
        logging.ERROR: RED,
        logging.CRITICAL: BOLD_RED,
    }

    FORMAT = '%(asctime)s %(levelname)-8s [%(name)s] %(message)s'
    DATE_FORMAT = '%Y-%m-%dT%H:%M:%S'

    def __init__(self, use_color=None):
        super().__init__(fmt=self.FORMAT, datefmt=self.DATE_FORMAT)

        if use_color is None:
            use_color = sys.stdout.isatty()

        self.use_color = use_color

    def format(self, record):
        line = super().format(record)

        if not self.use_color:
            return line

        color = self.COLORS.get(record.levelno, '')
        if not color:
            return line

        return color + line + self.RESET

    def formatTime(self, record, datefmt=None):
        """Return the record time in UTC, with milliseconds.

        The JSON format also writes UTC. The two formats then show the
        same time.
        """
        moment = datetime.fromtimestamp(record.created, tz=timezone.utc)
        return '{}.{:03d}'.format(
            moment.strftime(datefmt or self.DATE_FORMAT),
            moment.microsecond // 1000,
        )


class Log:
    """Entry point of the logging setup."""

    # Kept for backward compatibility. The root logger level is the
    # source of truth.
    log_level = DEFAULT_LEVEL

    @staticmethod
    def setup_logging(name=None):
        """Configure the root logger once, then return a named logger.

        You can call this function more than one time. The first call
        attaches the handler. The next calls only return the logger.
        """
        if not _configured or _root_handler() is None:
            Log._configure()

        return logging.getLogger(name)

    @staticmethod
    def _configure():
        """Attach the handler of this module to the root logger."""
        global _configured

        with _lock:
            # A second thread can wait here after the first thread
            # attaches the handler. Read the root logger again.
            if _root_handler() is None:
                handler = logging.StreamHandler(sys.stdout)
                handler.name = HANDLER_NAME
                handler.setFormatter(_formatter_from_env())
                logging.root.addHandler(handler)

                # A setup that makes the handler reads the environment.
                # A later call to set_level keeps its value until the
                # handler goes away.
                Log.set_level(_level_from_env())
                logging.captureWarnings(True)

            _configured = True

    @staticmethod
    def set_level(level):
        """Set the level of the root logger.

        The level is a level name, such as TRACE, or the matching
        integer.
        """
        if isinstance(level, str):
            name = level.strip().upper()
            if name not in LEVEL_NAMES:
                raise ValueError(f'Unknown log level: {level}')
            level = LEVEL_NAMES[name]
        elif level not in LEVEL_NAMES.values():
            # An unknown integer gives a record level with no name.
            raise ValueError(f'Unknown log level: {level}')

        Log.log_level = level
        logging.root.setLevel(level)

    @staticmethod
    def enable_debug():
        """Set the root logger to the DEBUG level.

        This function changes the root logger only. A level that
        silence() puts on a named logger stays in place.
        """
        Log.set_level(logging.DEBUG)

    @staticmethod
    def silence(name, level=logging.WARNING):
        """Put a minimum level on a noisy logger.

        Use this function on a third party logger that writes too much.
        """
        logging.getLogger(name).setLevel(level)

    @staticmethod
    def capture(*names):
        """Send the records of other loggers to the root handler.

        Some frameworks attach their own handler. This function removes
        that handler and turns propagation on again. The function also
        removes the level of the logger: the logger then follows the
        root level.
        """
        for name in names:
            logger = logging.getLogger(name)
            logger.handlers.clear()
            logger.propagate = True
            logger.setLevel(logging.NOTSET)
