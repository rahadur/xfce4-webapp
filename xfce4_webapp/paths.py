"""Filesystem locations, following the XDG Base Directory spec."""

from __future__ import annotations

import os
from pathlib import Path

APP_ID = "xfce4-webapp"


def data_home() -> Path:
    env = os.environ.get("XDG_DATA_HOME")
    return Path(env) if env else Path.home() / ".local" / "share"


def applications_dir() -> Path:
    """Where XFCE (garcon) looks for the user's .desktop launchers."""
    return data_home() / "applications"


def app_data_dir() -> Path:
    return data_home() / APP_ID


def icons_dir() -> Path:
    return app_data_dir() / "icons"


def profiles_dir() -> Path:
    return app_data_dir() / "profiles"
