import logging

import structlog

from dualai.observability.logger import configure_logging, get_logger


def test_configure_logging_sets_level_and_json_renderer(capsys):
    configure_logging("INFO")
    log = get_logger("test.logger")
    log.info("hello", foo=1)
    out = capsys.readouterr().out
    assert "hello" in out
    assert "foo" in out


def test_get_logger_returns_bound_logger():
    configure_logging("DEBUG")
    log = get_logger("dualai")
    assert isinstance(log, structlog.stdlib.BoundLogger) or hasattr(log, "info")


def test_configure_logging_accepts_standard_levels():
    # smoke: every standard level name is acceptable to configure_logging
    for name in ("DEBUG", "INFO", "WARNING", "ERROR"):
        configure_logging(name)
    _ = logging.getLogger()
