"""Module for capturing and recording conversion software provenance."""

from __future__ import annotations

from datetime import datetime, timezone
from importlib import metadata
import json
import os
import platform
import re

CORE_PACKAGES = ("sovabids", "mne", "mne-bids")
PROVENANCE_FILENAME = "provenance.json"


def _normalize_dist_name(name: str) -> str:
    """Normalize a distribution name per PEP 503."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _get_package_version(dist_name: str) -> str:
    """Return the installed version of a distribution, or ``'unknown'``."""
    try:
        return metadata.version(dist_name)
    except metadata.PackageNotFoundError:
        if dist_name == "sovabids":
            from sovabids import __version__

            return __version__
        return "unknown"


def get_software_versions(packages=CORE_PACKAGES) -> dict:
    """Collect versions of Python and core conversion packages.

    Parameters
    ----------
    packages : iterable of str, optional
        Distribution names whose versions should be queried. Defaults to
        ``('sovabids', 'mne', 'mne-bids')``.

    Returns
    -------
    dict
        Mapping with ``'python'`` and one entry per requested package name.
    """
    versions = {"python": platform.python_version()}
    for pkg in packages:
        versions[pkg] = _get_package_version(pkg)
    return versions


def get_installed_packages() -> list:
    """Return a sorted ``pip freeze``-style list of installed packages.

    Uses :func:`importlib.metadata.distributions` so it works in ``pip``,
    ``uv``, and ``conda`` environments without requiring ``pip`` to be
    installed or spawning a subprocess.

    Returns
    -------
    list of str
        Sorted ``'Name==Version'`` strings, deduplicated by normalized
        package name.
    """
    seen = {}
    for dist in metadata.distributions():
        dist_meta = dist.metadata
        if not dist_meta or "Name" not in dist_meta:
            continue
        name = dist_meta["Name"]
        version = dist.version
        if not name or not version:
            continue
        key = _normalize_dist_name(name)
        if key not in seen:
            seen[key] = (name, version)
    return [
        f"{name}=={version}"
        for name, version in sorted(seen.values(), key=lambda item: item[0].lower())
    ]


def collect_provenance(include_environment: bool = True) -> dict:
    """Build a structured provenance dictionary for the current environment.

    Parameters
    ----------
    include_environment : bool, optional
        If ``True`` (default), include the full sorted list of installed
        ``'Name==Version'`` packages under ``'environment'``.

    Returns
    -------
    dict
        Provenance dictionary containing ``'timestamp'`` (UTC ISO 8601),
        ``'python'``, ``'platform'``, ``'packages'``, and optionally
        ``'environment'``.
    """
    provenance = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "packages": {pkg: _get_package_version(pkg) for pkg in CORE_PACKAGES},
    }
    if include_environment:
        provenance["environment"] = get_installed_packages()
    return provenance


def format_versions_summary(provenance: dict | None = None) -> str:
    """Format core software versions as a concise one-line log summary.

    Parameters
    ----------
    provenance : dict | None, optional
        Provenance dictionary returned by :func:`collect_provenance`. If
        ``None``, current versions are queried directly.

    Returns
    -------
    str
        Human-readable summary such as
        ``'sovabids=0.1.0, mne=1.8.0, mne-bids=0.15.0, python=3.11.0'``.
    """
    if provenance is None:
        versions = get_software_versions()
        packages = {pkg: versions[pkg] for pkg in CORE_PACKAGES}
        python_ver = versions["python"]
    else:
        packages = provenance.get("packages", {})
        python_ver = provenance.get("python", platform.python_version())

    parts = [f"{pkg}={packages.get(pkg, 'unknown')}" for pkg in CORE_PACKAGES]
    parts.append(f"python={python_ver}")
    return ", ".join(parts)


def write_provenance(
    bids_path,
    provenance: dict | None = None,
    include_environment: bool = True,
) -> str:
    """Write conversion software provenance under ``bids_path/code/sovabids/``.

    Parameters
    ----------
    bids_path : str | pathlib.Path
        Root directory of the output BIDS dataset.
    provenance : dict | None, optional
        Pre-collected provenance dictionary. If ``None``,
        :func:`collect_provenance` is called.
    include_environment : bool, optional
        Passed to :func:`collect_provenance` when ``provenance`` is ``None``.

    Returns
    -------
    str
        Full path to the written ``provenance.json`` file.
    """
    bids_root = os.path.expanduser(os.path.expandvars(os.fspath(bids_path)))
    if provenance is None:
        provenance = collect_provenance(include_environment=include_environment)

    code_dir = os.path.join(bids_root, "code", "sovabids")
    os.makedirs(code_dir, exist_ok=True)
    out_path = os.path.join(code_dir, PROVENANCE_FILENAME)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(provenance, fh, indent=2)
        fh.write("\n")
    return out_path
