#!/usr/bin/env python3
"""Scan outgoing Git revisions without reading untracked local state."""

import argparse
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile


class PublicationError(Exception):
    pass


def git(root, *args):
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    if result.returncode:
        raise PublicationError("Cannot resolve the selected Git objects; publication stopped.")
    return result.stdout


def valid_oid(value):
    return re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", value) is not None


def scanner():
    binary = shutil.which("gitleaks")
    if not binary:
        raise PublicationError("Gitleaks is required on PATH before pushing.")
    result = subprocess.run([binary, "version"], capture_output=True, text=True)
    match = re.search(r"\b(\d+)\.(\d+)\.(\d+)\b", result.stdout)
    if result.returncode or not match or tuple(map(int, match.groups())) < (8, 30, 1):
        raise PublicationError("Gitleaks 8.30.1 or newer is required before pushing.")
    return binary


def scan(binary, mode, source, config, temporary, scope, log_opts=None, content=None):
    report = temporary / "findings.json"
    report.unlink(missing_ok=True)
    ignore = temporary / "empty.ignore"
    ignore.touch()
    command = [binary, mode]
    if source is not None:
        command.append(str(source))
    command += ["--config", str(config), "--redact=100", "--no-banner",
                "--ignore-gitleaks-allow", "--gitleaks-ignore-path", str(ignore),
                "--max-archive-depth", "2", "--report-format", "json",
                "--report-path", str(report)]
    if log_opts is not None:
        command.append("--log-opts=" + log_opts)
    result = subprocess.run(command, input=content, capture_output=True)
    try:
        findings = json.loads(report.read_text())
    except (OSError, ValueError):
        raise PublicationError("Gitleaks could not complete the " + scope + " scan; publication stopped.")
    if findings:
        for finding in findings:
            path = finding.get("File", "")
            if source is not None and mode == "dir":
                path = path.removeprefix(str(source) + os.sep)
            print(json.dumps({"scope": scope, "file": path,
                              "line": finding.get("StartLine"), "rule": finding.get("RuleID"),
                              "commit": finding.get("Commit", "")}), file=sys.stderr)
        raise PublicationError("Possible secrets found. Review the redacted locations before pushing.")
    if result.returncode:
        raise PublicationError("Gitleaks failed during the " + scope + " scan; publication stopped.")


def snapshot(root, revision, destination):
    destination.mkdir()
    entries = git(root, "ls-tree", "-rz", "--full-tree", revision)
    with subprocess.Popen(["git", "-C", str(root), "cat-file", "--batch"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as batch:
        try:
            for entry in entries.split(b"\0"):
                if not entry:
                    continue
                metadata, raw_path = entry.split(b"\t", 1)
                _, kind, oid = metadata.split()
                if kind != b"blob":
                    raise PublicationError("Submodule publication needs a separate review; publication stopped.")
                relative = PurePosixPath(os.fsdecode(raw_path))
                if relative.is_absolute() or ".." in relative.parts:
                    raise PublicationError("Unsafe tracked path; publication stopped.")
                target = destination.joinpath(*relative.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                batch.stdin.write(oid + b"\n")
                batch.stdin.flush()
                result = batch.stdout.readline().split()
                if len(result) != 3 or result[:2] != [oid, b"blob"]:
                    raise PublicationError("Cannot materialize the selected Git blob.")
                size = int(result[2])
                # Materialize a symlink's blob as text; never follow its target.
                with target.open("wb") as output:
                    while size:
                        block = batch.stdout.read(min(size, 1024 * 1024))
                        if not block:
                            raise PublicationError("Incomplete selected Git blob.")
                        output.write(block)
                        size -= len(block)
                if batch.stdout.read(1) != b"\n":
                    raise PublicationError("Invalid Git blob stream.")
        finally:
            batch.stdin.close()
        if batch.wait():
            raise PublicationError("Cannot materialize the selected Git tree.")


def main_only(root, remote, rows):
    if len(rows) != 1 or remote != "origin":
        raise PublicationError("Publish one main update to origin/main.")
    local_ref, local_oid, remote_ref, remote_oid = rows[0]
    main = "refs/heads/main"
    if (remote_ref != main or not local_oid.strip("0") or
            local_ref not in {main, "HEAD", local_oid} or
            git(root, "symbolic-ref", "--quiet", "HEAD").strip().decode() != main or
            git(root, "rev-parse", "--verify", main).strip().decode() != local_oid):
        raise PublicationError("Only the checked-out main can update origin/main.")
    if remote_oid.strip("0"):
        try:
            git(root, "merge-base", "--is-ancestor", remote_oid, local_oid)
        except PublicationError:
            raise PublicationError("Fetch origin/main and publish a fast-forward update.") from None
    archives = git(root, "for-each-ref", "--format=%(objectname)",
                   "refs/archive/", "refs/heads/archive").decode().splitlines()
    for archive in set(archives):
        result = subprocess.run(["git", "-C", str(root), "merge-base", archive, local_oid],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode == 0:
            raise PublicationError("The outgoing commit shares history with a local archive.")
        if result.returncode != 1:
            raise PublicationError("Cannot establish that main excludes local archive ancestry.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main-only", action="store_true")
    parser.add_argument("--verify-command")
    parser.add_argument("remote", nargs="?")
    parser.add_argument("url", nargs="?")
    args = parser.parse_args()
    os.environ["GIT_NO_REPLACE_OBJECTS"] = "1"
    rows = []
    for line in sys.stdin:
        fields = line.split()
        if not fields:
            continue
        if len(fields) != 4 or not valid_oid(fields[1]) or not valid_oid(fields[3]):
            raise PublicationError("Invalid pre-push input; publication stopped.")
        rows.append(fields)
    if not rows:
        return
    root = Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip())
    if args.main_only:
        main_only(root, args.remote, rows)
    updates = [(row[1], row[3]) for row in rows if row[1].strip("0")]
    if not updates:
        return
    if args.verify_command:
        if not args.main_only:
            raise PublicationError("Behavior verification requires the main-only gate.")
        local_oid, remote_oid = updates[0]
        subprocess.run([args.verify_command, "--changed", remote_oid, local_oid, "--publication"],
                       cwd=root, check=True)
    if git(root, "rev-parse", "--is-shallow-repository").strip() == b"true":
        raise PublicationError("A shallow checkout cannot verify complete outgoing history; publication stopped.")
    binary = scanner()
    with tempfile.TemporaryDirectory(prefix="git-publication-") as directory:
        temporary = Path(directory)
        config = temporary / "reviewed.toml"
        config_revision = rows[0][1] if args.main_only else "HEAD"
        config.write_bytes(git(root, "show", f"{config_revision}:.gitleaks.toml"))
        checked_trees = set()
        for local_oid, remote_oid in dict.fromkeys(updates):
            obj = local_oid
            while git(root, "cat-file", "-t", obj).strip() == b"tag":
                tag = git(root, "cat-file", "tag", obj)
                scan(binary, "stdin", None, config, temporary, "tag annotation", content=tag)
                obj = tag.splitlines()[0].split()[1].decode("ascii")
                if not valid_oid(obj):
                    raise PublicationError("Invalid tag target; publication stopped.")
            revision = git(root, "rev-parse", "--verify", local_oid + "^{commit}").decode().strip()
            remote = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify",
                                     remote_oid + "^{commit}"], capture_output=True, text=True)
            selection = remote.stdout.strip() + ".." + revision if not remote.returncode else revision
            scan(binary, "git", root, config, temporary, "outgoing history",
                 log_opts="--no-ext-diff --no-textconv --full-history --root "
                          "--diff-merges=first-parent " + selection)
            if revision not in checked_trees:
                tree = temporary / ("tree-" + revision)
                snapshot(root, revision, tree)
                scan(binary, "dir", tree, config, temporary, "published tree")
                checked_trees.add(revision)
    if args.main_only:
        main_only(root, args.remote, rows)
    print("Publication checks passed: outgoing history and selected trees.", file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except (PublicationError, OSError, subprocess.SubprocessError) as error:
        print("Publication blocked: " + str(error), file=sys.stderr)
        sys.exit(1)
