#!/usr/bin/env python3
"""Install an independent local copy for Orca agents. Never replace an unrelated skill."""

import argparse
import json
import os
from pathlib import Path
import shutil
import tempfile
from datetime import datetime, timezone

SOURCE = Path(__file__).resolve().parent / "adaptive-orchestrator"


def install(home, update=False):
    common = home / ".agents/skills"
    target = common / SOURCE.name
    links = [
        home / p / "skills" / SOURCE.name
        for p in (".codex", ".claude", ".cursor")
        if (home / p / "skills").is_dir()
    ]
    for link in links:
        if os.path.lexists(link) and not (link.is_symlink() and link.resolve() == target.resolve()):
            raise ValueError(f"Refusing to replace {link}")
    common.mkdir(parents=True, exist_ok=True)
    if target.is_symlink() or (target.exists() and not (target / "scripts/orchestrator.py").is_file()):
        raise ValueError(f"Unexpected install path {target}")
    backup = None
    with tempfile.TemporaryDirectory(dir=common, prefix=".adaptive-install-") as stage:
        candidate = Path(stage) / SOURCE.name
        shutil.copytree(
            SOURCE, candidate, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")
        )

        def manifest(directory):
            return {
                p.relative_to(directory): (p.read_bytes(), p.stat().st_mode & 0o777)
                for p in directory.rglob("*")
                if p.is_file() and "__pycache__" not in p.parts
            }

        if target.exists() and manifest(target) != manifest(candidate):
            if not update:
                raise ValueError(
                    "Existing installation differs. Use --update to back up and replace it."
                )
            backups = home / ".local/state/adaptive-orchestrator/backups"
            backups.mkdir(parents=True, exist_ok=True, mode=0o700)
            backup = backups / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
            target.rename(backup)
        try:
            if not target.exists():
                candidate.rename(target)
        except OSError:
            if backup and not target.exists():
                backup.rename(target)
            raise
    for link in links:
        if not link.is_symlink():
            link.symlink_to(os.path.relpath(target, link.parent), target_is_directory=True)
    return {
        "installed": str(target),
        "links": [str(p) for p in links],
        "backup": str(backup) if backup else None,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--update", action="store_true")
    args = cli.parse_args()
    print(json.dumps(install(Path.home(), args.update)))
