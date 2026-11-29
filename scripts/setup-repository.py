#!/usr/bin/env python3
"""Activate this clone's publication hook, or check it without changes."""

import argparse
import os
from pathlib import Path
import subprocess
import sys

from check_git_publication import PublicationError, scanner


ROOT = Path(__file__).resolve().parents[1]


def git(*args, root=ROOT):
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=True,
    ).stdout.strip()


def setup(root, *, check, dispatchers=()):
    def config(key):
        result = subprocess.run(["git", "-C", str(root), "config", "--get", key],
                                capture_output=True, text=True)
        if result.returncode not in (0, 1):
            raise PublicationError(f"Cannot read Git config {key}.")
        return result.stdout.strip()

    scanner()
    hooks = Path(git("rev-parse", "--git-common-dir", root=root))
    hooks = (root / hooks / "hooks").resolve()
    tracked = root / ".githooks"
    hook = tracked / "pre-push"
    if not hook.is_file() or not os.access(hook, os.X_OK) or not (root / ".gitleaks.toml").is_file():
        raise PublicationError("Missing executable publication hook or Gitleaks configuration.")
    desired = str(hooks) if dispatchers else ".githooks"
    current = config("core.hooksPath")
    if current and current != desired:
        raise PublicationError("Existing hooksPath requires composition before activation.")
    if not current and not dispatchers:
        active = [path for path in hooks.glob("*")
                  if path.is_file() and not path.name.endswith(".sample") and os.access(path, os.X_OK)]
        if active:
            raise PublicationError("Existing default hooks require composition before activation.")

    missing = []
    for name in dispatchers:
        source = tracked / f"dispatch-{name}"
        destination = hooks / name
        if not source.is_file():
            raise PublicationError(f"Missing dispatcher {source.name}.")
        if destination.exists() or destination.is_symlink():
            if destination.is_symlink() or destination.read_bytes() != source.read_bytes():
                raise PublicationError(f"Existing {name} requires composition before activation.")
        if not os.access(destination, os.X_OK):
            missing.append((source, destination))

    settings = {"core.hooksPath": desired, "push.default": "simple", "pull.ff": "only"}
    pending = {key: value for key, value in settings.items() if config(key) != value}
    if check and (missing or pending):
        raise PublicationError("Run python3 scripts/setup-repository.py to activate project hooks.")
    for source, destination in missing:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read_bytes())
        destination.chmod(0o755)
    for key, value in pending.items():
        git("config", "--local", key, value, root=root)
    print("Repository publication setup verified.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Read-only verification")
    args = parser.parse_args()
    if not (ROOT / "scripts/check_git_publication.py").is_file():
        raise PublicationError("Missing publication checker.")
    setup(ROOT, check=args.check)


if __name__ == "__main__":
    try:
        main()
    except (PublicationError, OSError, subprocess.SubprocessError) as error:
        print("Repository setup failed. " + str(error), file=sys.stderr)
        sys.exit(1)
