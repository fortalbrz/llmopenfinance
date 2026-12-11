"""The package version, read from ``pyproject.toml``."""

import tomllib
from importlib import metadata
from pathlib import Path


def _read_version() -> str:
    """Return the version declared in ``pyproject.toml`` (the single source of truth).

    From a source checkout the file is read directly, so the version is never stale; from an installed package
    the metadata that was generated from it is used.

    Returns:
        str: The version, or ``"0+unknown"`` when neither source is available.
    """
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    try:
        with pyproject.open("rb") as handle:
            project = tomllib.load(handle).get("project", {})
        if project.get("name") == "llmopenfinance" and project.get("version"):
            return str(project["version"])
    except (OSError, tomllib.TOMLDecodeError):
        pass
    try:
        return metadata.version("llmopenfinance")
    except metadata.PackageNotFoundError:
        return "0+unknown"


__version__ = _read_version()
