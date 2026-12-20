"""Centralized logging configuration for OutreachCraft Studio."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.config import BASE_DIR

LOGS_DIR = BASE_DIR / "logs"


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """Configure console + rotating file logger for the backend."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOGS_DIR / "outreachcraft.log"

    root = logging.getLogger("outreachcraft")
    if root.handlers:
        return root

    root.setLevel(level)
    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root.addHandler(console)

    file_handler = RotatingFileHandler(
        log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    return root


logger = setup_logging()
