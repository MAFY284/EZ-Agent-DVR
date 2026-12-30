"""Registro de la aplicación (archivo rotativo en el directorio compartido)."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from . import paths

_LOGGER_NAME = "cctv_desktop"


def setup_logging() -> logging.Logger:
    logger = logging.getLogger(_LOGGER_NAME)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    try:
        fh = RotatingFileHandler(
            str(paths.app_log_file()), maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        logger.addHandler(fh)
    except OSError:
        pass
    logger.propagate = False
    return logger


def get_logger() -> logging.Logger:
    return setup_logging()
