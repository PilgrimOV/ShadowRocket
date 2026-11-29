import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


def synthetic_credential():
    # Assemble a recognizable test token without a credential-shaped source literal.
    return "ghp_" + "".join(("aB3dE5", "fG7hJ9", "kL2mN4", "pQ6rS8", "tU0vW1", "xY3zA5"))


class GitPublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="publication-hook-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / "source"
        self.remote = self.root / "remote.git"
        self.repo.mkdir()
        self.env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Publication Test")
        self.git("config", "user.email", "publication@example.invalid")
        self.git("init", "-q", "--bare", str(self.remote))
        self.git("remote", "add", "origin", str(self.remote))
        self.git("config", "core.hooksPath", ".githooks")
        for relative in (".githooks/pre-push", "scripts/check_git_publication.py",
                         "scripts/setup-repository.py", ".gitleaks.toml"):
            target = self.repo / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / relative, target)
        (self.repo / "README.md").write_text("Public source fixture.\n")
        self.commit("Initial source")

    def git(self, *args, check=True):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, check=check)

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "-q", "-m", message)

    def push(self):
        return self.git("push", "origin", "HEAD:refs/heads/main", check=False)

    def scan_all_refs(self, *refs):
        hooks = self.repo / ".git" / "generic-scan"
        hooks.mkdir(exist_ok=True)
        target = hooks / "pre-push"
        target.write_text((self.repo / ".githooks/pre-push").read_text().replace(" --main-only", ""))
        target.chmod(0o755)
        return self.git("-c", f"core.hooksPath={hooks}", "push", "origin", *refs, check=False)

    def test_strict_hook_rejects_tags_side_branches_and_main_deletion(self):
        self.assertEqual(self.push().returncode, 0)
        self.git("branch", "side")
        self.git("tag", "fixture-tag")
        for ref in ("side", "refs/tags/fixture-tag", ":refs/heads/main"):
            with self.subTest(ref=ref):
                result = self.git("push", "origin", ref, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Only the checked-out main", result.stderr)
        self.assertIn("refs/heads/main", self.git("ls-remote", "origin", "refs/heads/main").stdout)

    def test_strict_hook_rejects_shared_ancestry_with_an_earlier_archive_commit(self):
        tree = self.git("rev-parse", "HEAD^{tree}").stdout.strip()
        first = self.git("commit-tree", tree, "-m", "First retirement").stdout.strip()
        later = self.git("commit-tree", tree, "-p", first, "-m", "Second retirement").stdout.strip()
        self.git("update-ref", "refs/archive/retired", later)
        main = self.git("rev-parse", "HEAD").stdout.strip()
        merge = self.git("commit-tree", tree, "-p", main, "-p", first, "-m", "Accidental merge").stdout.strip()
        self.git("update-ref", "refs/heads/main", merge)
        result = self.push()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("shares history with a local archive", result.stderr)

    def setup_repository(self, *args):
        return subprocess.run(
            [sys.executable, "scripts/setup-repository.py", *args],
            cwd=self.repo, env=self.env, capture_output=True, text=True,
        )

    def test_setup_activates_once_and_check_is_read_only(self):
        self.git("config", "--unset", "core.hooksPath")
        before = (self.repo / ".git/config").read_bytes()
        missing = self.setup_repository("--check")
        self.assertNotEqual(missing.returncode, 0)
        self.assertEqual((self.repo / ".git/config").read_bytes(), before)
        activated = self.setup_repository()
        self.assertEqual(activated.returncode, 0, activated.stderr)
        after = (self.repo / ".git/config").read_bytes()
        checked = self.setup_repository("--check")
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertEqual(self.setup_repository().returncode, 0)
        self.assertEqual((self.repo / ".git/config").read_bytes(), after)

    def test_setup_preserves_conflicting_hooks_and_default_hooks(self):
        self.git("config", "core.hooksPath", "existing-hooks")
        before = (self.repo / ".git/config").read_bytes()
        result = self.setup_repository()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("composition", result.stderr)
        self.assertEqual((self.repo / ".git/config").read_bytes(), before)
        self.git("config", "--unset", "core.hooksPath")
        hook = self.repo / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexit 0\n")
        hook.chmod(0o755)
        result = self.setup_repository()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("default hooks", result.stderr)
        self.assertEqual(hook.read_text(), "#!/bin/sh\nexit 0\n")

    def test_setup_preserves_an_inherited_hooks_path(self):
        self.git("config", "--unset", "core.hooksPath")
        global_config = self.root / "fixture.gitconfig"
        global_config.write_text('[core]\n    hooksPath = inherited-hooks\n')
        self.env["GIT_CONFIG_GLOBAL"] = str(global_config)
        before = (self.repo / ".git/config").read_bytes()
        result = self.setup_repository()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.repo / ".git/config").read_bytes(), before)

    def test_missing_scanner_blocks_the_real_hook(self):
        commands = self.root / "commands"
        commands.mkdir()
        (commands / "git").symlink_to(shutil.which("git"))
        (commands / "python3").symlink_to(sys.executable)
        env = dict(self.env, PATH=str(commands))
        revision = self.git("rev-parse", "HEAD").stdout.strip()
        payload = f"refs/heads/main {revision} refs/heads/main {'0' * 40}\n"
        result = subprocess.run(
            [str(self.repo / ".githooks/pre-push"), "origin"], cwd=self.repo, env=env,
            input=payload, text=True, capture_output=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Gitleaks is required", result.stderr)

    def test_symlink_blob_is_scanned_without_reading_target(self):
        private = self.root / "private-fixture.txt"
        private.write_text(synthetic_credential())
        (self.repo / "reference.txt").symlink_to(private)
        self.commit("Synthetic external symlink")
        result = self.push()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_secret_removed_from_tip_still_blocks_publication(self):
        credential = synthetic_credential()
        path = self.repo / "fixture.txt"
        path.write_text("access_token = " + credential + "\n")
        self.commit("Introduce synthetic credential")
        path.unlink()
        self.commit("Remove synthetic credential from current tree")
        pushed = self.push()
        self.assertNotEqual(pushed.returncode, 0, "Secret-bearing outgoing history was published")
        self.assertIn("github-pat", pushed.stderr)
        self.assertNotIn(credential, pushed.stdout + pushed.stderr)
        remote = self.git("ls-remote", "origin", "refs/heads/main")
        self.assertEqual(remote.stdout, "")

    def test_merge_only_secret_removed_before_tip_blocks_first_and_later_pushes(self):
        for first_publication in (True, False):
            with self.subTest(first_publication=first_publication):
                if not first_publication:
                    self.assertEqual(self.push().returncode, 0)
                self.git("switch", "-qc", "side")
                (self.repo / "side.txt").write_text("Side fixture\n")
                self.commit("Side fixture")
                self.git("switch", "-q", "main")
                (self.repo / "main.txt").write_text("Main fixture\n")
                self.commit("Main fixture")
                self.git("merge", "--no-commit", "--no-ff", "side")
                credential = synthetic_credential()
                path = self.repo / "fixture.txt"
                path.write_text("access_token = " + credential + "\n")
                self.commit("Synthetic merge resolution")
                self.git("rm", path.name)
                self.commit("Clean tip after merge")
                pushed = self.push()
                self.assertNotEqual(pushed.returncode, 0)
                self.assertIn('"scope": "outgoing history"', pushed.stderr)
                self.assertIn("github-pat", pushed.stderr)
                self.assertNotIn(credential, pushed.stdout + pushed.stderr)
                self.git("reset", "--hard", "HEAD~3")
                self.git("branch", "-D", "side")

    def test_clean_push_ignores_untracked_private_files(self):
        (self.repo / ".git/info/exclude").write_text("private.env\n")
        credential = synthetic_credential()
        (self.repo / "private.env").write_text(credential)
        pushed = self.push()
        self.assertEqual(pushed.returncode, 0, pushed.stderr)
        self.assertIn("Publication checks passed", pushed.stderr)

    def test_snapshot_blocks_secret_already_present_on_remote(self):
        credential = synthetic_credential()
        (self.repo / "fixture.txt").write_text(credential)
        self.commit("Synthetic contaminated remote")
        self.git("-c", "core.hooksPath=/dev/null", "push", "origin", "HEAD:refs/heads/main")
        (self.repo / "README.md").write_text("Unrelated clean update.\n")
        self.commit("Update documentation")
        pushed = self.push()
        self.assertNotEqual(pushed.returncode, 0)
        self.assertIn('"scope": "published tree"', pushed.stderr)
        self.assertIn("github-pat", pushed.stderr)
        self.assertNotIn(credential, pushed.stderr)

    def test_uncommitted_config_cannot_disable_scanning(self):
        credential = synthetic_credential()
        (self.repo / "fixture.txt").write_text(credential)
        self.commit("Synthetic credential")
        (self.repo / ".gitleaks.toml").write_text("invalid scanner configuration")
        pushed = self.push()
        self.assertNotEqual(pushed.returncode, 0)
        self.assertIn("github-pat", pushed.stderr)

    def test_annotated_tag_is_checked_for_secrets(self):
        credential = synthetic_credential()
        self.git("tag", "-a", "fixture-tag", "-m", credential)
        pushed = self.scan_all_refs("refs/tags/fixture-tag")
        self.assertNotEqual(pushed.returncode, 0)
        self.assertIn('"scope": "tag annotation"', pushed.stderr)
        self.assertNotIn(credential, pushed.stderr)

    def test_clean_annotated_tag_can_be_published(self):
        self.git("tag", "-a", "fixture-tag", "-m", "Synthetic release")
        pushed = self.scan_all_refs("refs/tags/fixture-tag")
        self.assertEqual(pushed.returncode, 0, pushed.stderr)

    def test_one_unsafe_ref_blocks_the_whole_push(self):
        self.git("checkout", "-q", "-b", "fixture-feature")
        credential = synthetic_credential()
        (self.repo / "fixture.txt").write_text(credential)
        self.commit("Synthetic unsafe branch")
        self.git("checkout", "-q", "main")
        pushed = self.scan_all_refs("refs/heads/main", "refs/heads/fixture-feature")
        self.assertNotEqual(pushed.returncode, 0)
        self.assertIn("github-pat", pushed.stderr)
        self.assertEqual(self.git("ls-remote", "origin", "refs/heads/*").stdout, "")

    def test_branch_deletion_does_not_require_content_scanning(self):
        self.assertEqual(self.push().returncode, 0)
        deleted = self.scan_all_refs(":refs/heads/main")
        self.assertEqual(deleted.returncode, 0, deleted.stderr)
        self.assertEqual(self.git("ls-remote", "origin", "refs/heads/main").stdout, "")

    def test_invalid_committed_config_blocks_publication(self):
        (self.repo / ".gitleaks.toml").write_text("not valid TOML")
        self.commit("Invalid configuration fixture")
        pushed = self.push()
        self.assertNotEqual(pushed.returncode, 0)
        self.assertIn("Gitleaks could not complete", pushed.stderr)

    def test_shallow_checkout_cannot_claim_complete_history_scan(self):
        self.assertEqual(self.push().returncode, 0)
        shallow = self.root / "shallow"
        self.git("clone", "-q", "--depth=1", "--branch", "main", self.remote.as_uri(), str(shallow))
        self.repo = shallow
        self.git("config", "user.name", "Publication Test")
        self.git("config", "user.email", "publication@example.invalid")
        self.git("config", "core.hooksPath", ".githooks")
        (self.repo / "README.md").write_text("Shallow clone update.\n")
        self.commit("Update shallow fixture")
        pushed = self.push()
        self.assertNotEqual(pushed.returncode, 0)
        self.assertIn("shallow checkout", pushed.stderr)


    def test_security_test_source_can_be_published(self):
        path = self.repo / "scripts/tests/test_git_publication.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(Path(__file__).read_bytes())
        self.commit("Publish security regression source")
        pushed = self.push()
        self.assertEqual(pushed.returncode, 0, pushed.stderr)


if __name__ == "__main__":
    unittest.main()
