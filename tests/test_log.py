"""Logging tests: root handler, JSON output, TRACE level and environment."""
import io
import json
import logging
import os
import subprocess
import sys
import threading
import warnings
from datetime import datetime, timezone

import pytest

from pyutils import log as log_module
from pyutils.log import HANDLER_NAME, TRACE, ConsoleFormatter, Log


def root_handlers():
    """Return the handlers of this module on the root logger."""
    return [
        handler for handler in logging.root.handlers
        if getattr(handler, 'name', None) == HANDLER_NAME
    ]


@pytest.fixture(autouse=True)
def clean_logging(monkeypatch):
    """Give each test a fresh logging state.

    The fixture removes the handler of the module and clears the
    configuration flag. After the test it puts back the root logger and
    the level, the handlers and the propagation of every named logger.
    monkeypatch restores the environment variables.
    """
    for name in ('LOG_LEVEL', 'LOG_FORMAT', 'DEBUG'):
        monkeypatch.delenv(name, raising=False)

    saved_handlers = list(logging.root.handlers)
    saved_level = logging.root.level
    saved_loggers = {
        name: (logger.level, logger.propagate, list(logger.handlers))
        for name, logger in logging.root.manager.loggerDict.items()
        if isinstance(logger, logging.Logger)
    }

    log_module._configured = False
    logging.root.handlers = [
        handler for handler in saved_handlers
        if getattr(handler, 'name', None) != HANDLER_NAME
    ]

    yield

    logging.root.handlers = saved_handlers
    logging.root.setLevel(saved_level)

    # A test can change a named logger or make a new one. Put every
    # logger back to its first state.
    for name, logger in list(logging.root.manager.loggerDict.items()):
        if not isinstance(logger, logging.Logger):
            continue
        if name in saved_loggers:
            level, propagate, handlers = saved_loggers[name]
            logger.setLevel(level)
            logger.propagate = propagate
            logger.handlers = handlers
        else:
            logger.setLevel(logging.NOTSET)
            logger.propagate = True
            logger.handlers = []

    logging.captureWarnings(False)
    log_module._configured = False


@pytest.fixture
def stream():
    """Read the output of the handler of the module."""
    buffer = io.StringIO()

    def read():
        log_module._root_handler().stream = buffer
        return buffer

    return read


def capture_output(stream, logger_name, action, name=None):
    """Run action on a fresh logger and return the written text."""
    Log.setup_logging(name)
    buffer = stream()
    action(logging.getLogger(logger_name))
    return buffer.getvalue()


def test_setup_logging_returns_named_logger():
    logger = Log.setup_logging('myapp')

    assert isinstance(logger, logging.Logger)
    assert logger.name == 'myapp'


def test_setup_logging_works_on_an_instance():
    """Old call sites use the instance form."""
    logger = Log().setup_logging('myapp.worker')

    assert logger.name == 'myapp.worker'
    assert len(root_handlers()) == 1


def test_setup_logging_returns_root_without_name():
    assert Log.setup_logging() is logging.root


def test_named_logger_keeps_propagation():
    logger = Log.setup_logging('myapp.worker')

    assert logger.propagate is True
    assert logger.handlers == []
    assert logger.level == logging.NOTSET


def test_setup_logging_is_idempotent():
    Log.setup_logging('myapp')
    Log.setup_logging('worker')

    assert len(root_handlers()) == 1


def test_setup_logging_skips_an_existing_handler():
    """A re-import clears the flag but must not add a second handler."""
    Log.setup_logging('myapp')
    log_module._configured = False
    Log.setup_logging('myapp')

    assert len(root_handlers()) == 1


def test_setup_logging_keeps_a_runtime_level_after_a_reimport():
    """A cleared flag must not put the environment level back."""
    Log.setup_logging('myapp')
    Log.set_level('ERROR')
    log_module._configured = False
    Log.setup_logging('myapp')

    assert logging.root.level == logging.ERROR


def test_setup_logging_attaches_the_handler_again_if_it_goes_away():
    Log.setup_logging('myapp')
    logging.root.handlers = []
    Log.setup_logging('myapp')

    assert len(root_handlers()) == 1


def test_concurrent_setup_makes_one_handler(monkeypatch, stream):
    monkeypatch.setenv('LOG_FORMAT', 'json')

    count = 8
    barrier = threading.Barrier(count)
    errors = []

    def worker():
        try:
            barrier.wait()
            Log.setup_logging('myapp')
        except Exception as error:  # pragma: no cover - reports a failure
            errors.append(error)

    threads = [threading.Thread(target=worker) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(root_handlers()) == 1

    buffer = stream()
    logging.getLogger('myapp').info('only once')

    assert buffer.getvalue().count('\n') == 1


def test_import_does_not_configure_logging():
    """An import must not touch the root logger of the application."""
    source = os.path.dirname(os.path.dirname(log_module.__file__))
    env = dict(os.environ)
    env['PYTHONPATH'] = os.pathsep.join(
        [source] + ([env['PYTHONPATH']] if env.get('PYTHONPATH') else [])
    )

    result = subprocess.run(
        [
            sys.executable, '-c',
            'import logging, pyutils;'
            'print(len(logging.root.handlers), logging.root.level)',
        ],
        capture_output=True, text=True, env=env, check=True,
    )

    assert result.stdout.strip() == '0 {}'.format(logging.WARNING)


def test_json_output_is_one_parseable_line(monkeypatch, stream):
    monkeypatch.setenv('LOG_FORMAT', 'json')

    output = capture_output(
        stream, 'myapp', lambda logger: logger.info('hello %s', 'world'),
    )

    assert output.count('\n') == 1

    record = json.loads(output)
    assert record['level'] == 'INFO'
    assert record['logger'] == 'myapp'
    assert record['message'] == 'hello world'
    assert record['timestamp'].endswith('Z')
    assert len(record['timestamp']) == len('2026-01-01T00:00:00.000Z')


def test_json_output_holds_extra_attributes(monkeypatch, stream):
    monkeypatch.setenv('LOG_FORMAT', 'json')

    output = capture_output(
        stream,
        'myapp',
        lambda logger: logger.info('done', extra={'job_id': 7, 'user': 'bob'}),
    )

    record = json.loads(output)
    assert record['job_id'] == 7
    assert record['user'] == 'bob'


def test_json_output_writes_a_datetime_extra(monkeypatch, stream):
    monkeypatch.setenv('LOG_FORMAT', 'json')
    moment = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)

    output = capture_output(
        stream,
        'myapp',
        lambda logger: logger.info('done', extra={'started': moment}),
    )

    record = json.loads(output)
    assert record['started'] == str(moment)


def test_json_output_survives_an_unserialisable_extra(monkeypatch, stream):
    """A circular container must not remove the record."""
    monkeypatch.setenv('LOG_FORMAT', 'json')
    circular = {}
    circular['self'] = circular

    output = capture_output(
        stream,
        'myapp',
        lambda logger: logger.info('cycle', extra={'payload': circular}),
    )

    assert output.count('\n') == 1

    record = json.loads(output)
    assert record['message'] == 'cycle'
    assert record['level'] == 'INFO'
    assert isinstance(record['payload'], str)


def test_json_output_survives_an_extra_with_a_bad_str(monkeypatch, stream):
    """An extra with a bad __str__ must not remove the record."""
    monkeypatch.setenv('LOG_FORMAT', 'json')

    class Bad:
        def __str__(self):
            raise RuntimeError('bad str')

    output = capture_output(
        stream,
        'myapp',
        lambda logger: logger.info('kept', extra={'payload': Bad()}),
    )

    assert output.count('\n') == 1

    record = json.loads(output)
    assert record['message'] == 'kept'
    assert record['level'] == 'INFO'


def test_json_output_survives_an_extra_with_a_bad_repr(monkeypatch, stream):
    """An extra with a bad __str__ and a bad __repr__ keeps the record."""
    monkeypatch.setenv('LOG_FORMAT', 'json')

    class Worse:
        def __str__(self):
            raise RuntimeError('bad str')

        def __repr__(self):
            raise RuntimeError('bad repr')

    output = capture_output(
        stream,
        'myapp',
        lambda logger: logger.info('kept', extra={'payload': Worse()}),
    )

    assert output.count('\n') == 1

    record = json.loads(output)
    assert record['message'] == 'kept'


def test_json_output_escapes_non_ascii(monkeypatch, stream):
    """ASCII output goes through a stream with any encoding."""
    monkeypatch.setenv('LOG_FORMAT', 'json')

    output = capture_output(
        stream, 'myapp', lambda logger: logger.info('café ✓'),
    )

    assert output.isascii()
    assert json.loads(output)['message'] == 'café ✓'


def test_json_output_drops_an_extra_with_a_reserved_name(monkeypatch, stream):
    monkeypatch.setenv('LOG_FORMAT', 'json')

    output = capture_output(
        stream,
        'myapp',
        lambda logger: logger.info('real', extra={'level': 'FAKE'}),
    )

    assert json.loads(output)['level'] == 'INFO'


def test_json_output_holds_the_exception_on_one_line(monkeypatch, stream):
    monkeypatch.setenv('LOG_FORMAT', 'json')

    def action(logger):
        try:
            raise ValueError('broken')
        except ValueError:
            logger.exception('task failed')

    output = capture_output(stream, 'myapp', action)

    assert output.count('\n') == 1

    record = json.loads(output)
    assert record['message'] == 'task failed'
    assert 'ValueError: broken' in record['exception']
    assert 'Traceback' in record['exception']


def test_json_output_has_no_exception_without_a_live_exception(monkeypatch, stream):
    """exc_info gives a tuple of None values outside an except block."""
    monkeypatch.setenv('LOG_FORMAT', 'json')

    output = capture_output(
        stream, 'myapp', lambda logger: logger.error('plain', exc_info=True),
    )

    record = json.loads(output)
    assert 'exception' not in record
    assert record['message'] == 'plain'


def test_json_output_holds_the_stack_on_one_line(monkeypatch, stream):
    monkeypatch.setenv('LOG_FORMAT', 'json')

    output = capture_output(
        stream, 'myapp', lambda logger: logger.info('here', stack_info=True),
    )

    assert output.count('\n') == 1

    record = json.loads(output)
    assert 'Stack (most recent call last)' in record['stack']
    assert not record['stack'].endswith('\n')


def test_warnings_go_to_the_handler(monkeypatch, stream):
    monkeypatch.setenv('LOG_FORMAT', 'json')

    Log.setup_logging('myapp')
    buffer = stream()

    with warnings.catch_warnings():
        warnings.simplefilter('always')
        # catch_warnings restores showwarning on exit, so arm the
        # capture again inside the block.
        logging.captureWarnings(True)
        warnings.warn('old function', UserWarning)

    record = json.loads(buffer.getvalue())
    assert record['logger'] == 'py.warnings'
    assert 'old function' in record['message']


def test_trace_method_exists_before_setup():
    assert hasattr(logging.Logger, 'trace')
    assert logging.getLevelName(TRACE) == 'TRACE'


def test_trace_emits_at_the_trace_level(monkeypatch, stream):
    monkeypatch.setenv('LOG_FORMAT', 'json')
    monkeypatch.setenv('LOG_LEVEL', 'TRACE')

    output = capture_output(
        stream, 'myapp', lambda logger: logger.trace('deep detail'),
    )

    record = json.loads(output)
    assert record['level'] == 'TRACE'
    assert record['message'] == 'deep detail'


def test_trace_stays_quiet_at_the_debug_level(monkeypatch, stream):
    monkeypatch.setenv('LOG_FORMAT', 'json')
    monkeypatch.setenv('LOG_LEVEL', 'DEBUG')

    output = capture_output(
        stream, 'myapp', lambda logger: logger.trace('deep detail'),
    )

    assert output == ''


def test_log_level_variable_wins(monkeypatch):
    monkeypatch.setenv('LOG_LEVEL', 'trace')
    Log.setup_logging('myapp')

    assert logging.root.level == TRACE


def test_debug_variable_selects_debug(monkeypatch):
    monkeypatch.setenv('DEBUG', 'True')
    Log.setup_logging('myapp')

    assert logging.root.level == logging.DEBUG


def test_default_level_is_info():
    Log.setup_logging('myapp')

    assert logging.root.level == logging.INFO


def test_log_level_beats_the_debug_variable(monkeypatch):
    monkeypatch.setenv('LOG_LEVEL', 'ERROR')
    monkeypatch.setenv('DEBUG', 'true')
    Log.setup_logging('myapp')

    assert logging.root.level == logging.ERROR


def test_invalid_log_level_falls_through(monkeypatch):
    monkeypatch.setenv('LOG_LEVEL', 'LOUD')
    monkeypatch.setenv('DEBUG', '1')
    Log.setup_logging('myapp')

    assert logging.root.level == logging.DEBUG


def test_set_level_accepts_a_name():
    Log.setup_logging('myapp')
    Log.set_level('warning')

    assert logging.root.level == logging.WARNING
    assert Log.log_level == logging.WARNING


def test_set_level_accepts_an_integer():
    Log.setup_logging('myapp')
    Log.set_level(TRACE)

    assert logging.root.level == TRACE


def test_set_level_rejects_an_unknown_name():
    Log.setup_logging('myapp')

    with pytest.raises(ValueError):
        Log.set_level('LOUD')


def test_set_level_rejects_an_unknown_integer():
    """An integer with no name gives records with no level name."""
    Log.setup_logging('myapp')

    with pytest.raises(ValueError):
        Log.set_level(3)


def test_enable_debug_sets_the_root_level():
    Log.setup_logging('myapp')
    Log.enable_debug()

    assert logging.root.level == logging.DEBUG


def test_enable_debug_keeps_a_silence_floor(monkeypatch, stream):
    monkeypatch.setenv('LOG_FORMAT', 'json')

    Log.setup_logging('myapp')
    Log.silence('noisy')
    Log.enable_debug()

    buffer = stream()
    noisy = logging.getLogger('noisy')
    noisy.debug('hidden')
    noisy.info('hidden')
    noisy.warning('shown')

    lines = buffer.getvalue().strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])['message'] == 'shown'


def test_capture_clears_a_foreign_handler(monkeypatch, stream):
    monkeypatch.setenv('LOG_FORMAT', 'json')

    framework = logging.getLogger('framework')
    framework.addHandler(logging.StreamHandler(io.StringIO()))
    framework.propagate = False
    framework.setLevel(logging.ERROR)

    Log.setup_logging('myapp')
    Log.capture('framework')

    assert framework.handlers == []
    assert framework.propagate is True
    assert framework.level == logging.NOTSET

    buffer = stream()
    framework.info('from the framework')

    assert json.loads(buffer.getvalue())['logger'] == 'framework'


def test_capture_takes_several_names(monkeypatch, stream):
    monkeypatch.setenv('LOG_FORMAT', 'json')

    for name in ('framework.error', 'framework.access'):
        logger = logging.getLogger(name)
        logger.addHandler(logging.StreamHandler(io.StringIO()))
        logger.propagate = False

    Log.setup_logging('myapp')
    Log.capture('framework.error', 'framework.access')

    buffer = stream()
    logging.getLogger('framework.error').warning('first')
    logging.getLogger('framework.access').warning('second')

    lines = buffer.getvalue().strip().splitlines()
    assert len(lines) == 2
    assert [json.loads(line)['logger'] for line in lines] == [
        'framework.error', 'framework.access',
    ]


def test_console_output_without_a_terminal(monkeypatch, stream):
    monkeypatch.setenv('LOG_FORMAT', 'console')
    monkeypatch.setattr('sys.stdout.isatty', lambda: False, raising=False)

    output = capture_output(
        stream, 'myapp', lambda logger: logger.warning('watch out'),
    )

    assert '\x1b[' not in output
    assert 'WARNING' in output
    assert '[myapp]' in output
    assert 'watch out' in output
    assert output.count('\n') == 1


def test_console_output_with_a_terminal():
    formatter = ConsoleFormatter(use_color=True)
    record = logging.LogRecord(
        'myapp', logging.ERROR, __file__, 1, 'boom', None, None,
    )

    line = formatter.format(record)

    assert line.startswith(ConsoleFormatter.RED)
    assert line.endswith(ConsoleFormatter.RESET)


def test_console_time_is_utc():
    formatter = ConsoleFormatter(use_color=False)
    record = logging.LogRecord(
        'myapp', logging.INFO, __file__, 1, 'now', None, None,
    )
    record.created = 1767225600.25  # 2026-01-01T00:00:00.250Z

    assert formatter.formatTime(record) == '2026-01-01T00:00:00.250'


def test_automatic_format_without_a_terminal(monkeypatch):
    monkeypatch.setattr('sys.stdout.isatty', lambda: False, raising=False)
    Log.setup_logging('myapp')

    assert isinstance(
        log_module._root_handler().formatter, log_module.JsonFormatter,
    )


def test_automatic_format_with_a_terminal(monkeypatch):
    monkeypatch.setattr('sys.stdout.isatty', lambda: True, raising=False)
    Log.setup_logging('myapp')

    assert isinstance(log_module._root_handler().formatter, ConsoleFormatter)
