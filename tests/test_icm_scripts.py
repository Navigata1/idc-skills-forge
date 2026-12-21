from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
SCAFFOLD_SH = REPO / "skills" / "workspace-scaffold" / "scripts" / "scaffold.sh"
AUDIT_SH = REPO / "skills" / "workspace-audit" / "scripts" / "audit.sh"


def bash_executable() -> str:
    if os.name != "nt":
        executable = shutil.which("bash")
        if executable is None:
            raise unittest.SkipTest("POSIX Bash is required for shell behavior tests")
        return executable

    candidates: list[Path] = []
    git = shutil.which("git")
    if git:
        git_path = Path(git).resolve()
        for parent in git_path.parents:
            candidates.extend((parent / "bin/bash.exe", parent / "usr/bin/bash.exe"))
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(variable)
        if base:
            candidates.extend(
                (Path(base) / "Git/bin/bash.exe", Path(base) / "Git/usr/bin/bash.exe")
            )

    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate).casefold()
        if key in seen or not candidate.is_file():
            continue
        seen.add(key)
        probe = subprocess.run(
            [str(candidate), "--noprofile", "--norc", "-c", "printf IDC_GIT_BASH"],
            text=True,
            capture_output=True,
            check=False,
        )
        if probe.returncode == 0 and probe.stdout == "IDC_GIT_BASH":
            return str(candidate)
    raise unittest.SkipTest("Git Bash is required for Windows shell behavior tests")


def bash_path(path: Path) -> str:
    resolved = path.resolve()
    if os.name != "nt":
        return str(resolved)
    drive = resolved.drive.rstrip(":").lower()
    if len(drive) != 1:
        raise unittest.SkipTest(f"Git Bash path conversion requires a drive path: {resolved}")
    suffix = resolved.as_posix()[len(resolved.drive) :]
    return f"/{drive}{suffix}"


def run_bash(script: Path, *arguments: object) -> subprocess.CompletedProcess[str]:
    converted = [
        bash_path(argument) if isinstance(argument, Path) else str(argument)
        for argument in arguments
    ]
    return subprocess.run(
        [bash_executable(), "--noprofile", "--norc", bash_path(script), *converted],
        text=True,
        capture_output=True,
        check=False,
    )


class IcmScriptTests(unittest.TestCase):
    def test_scaffold_emits_native_pointers_and_passes_audit_cleanly(self) -> None:
        with tempfile.TemporaryDirectory(prefix="idc-icm-clean-") as temporary:
            workspace = Path(temporary) / "studio"
            scaffold = run_bash(SCAFFOLD_SH, workspace, "writing production")
            self.assertEqual(scaffold.returncode, 0, scaffold.stderr or scaffold.stdout)

            self.assertEqual((workspace / "CLAUDE.md").read_text(encoding="utf-8"), "@AGENTS.md\n")
            self.assertEqual((workspace / "GEMINI.md").read_text(encoding="utf-8"), "@./AGENTS.md\n")
            self.assertTrue((workspace / "AGENTS.md").is_file())
            self.assertTrue((workspace / "inbox").is_dir())
            self.assertTrue((workspace / "evidence").is_dir())

            room_ctx = (workspace / "rooms" / "writing" / "CONTEXT.md").read_text(encoding="utf-8")
            self.assertIn("Inputs (Working):", room_ctx)
            self.assertIn("Inputs (Reference):", room_ctx)
            self.assertIn("check.md", room_ctx)
            self.assertIn("advisory unless enforced by a deterministic script or runner", room_ctx)
            self.assertIn("Trust:", room_ctx)
            self.assertIn("../../AGENTS.md", room_ctx)

            audit = run_bash(AUDIT_SH, workspace)
            self.assertEqual(audit.returncode, 0, audit.stderr or audit.stdout)
            self.assertIn("CLEAN", audit.stdout)
            self.assertNotIn("MISSING:", audit.stdout)
            self.assertNotIn("UNMAPPED:", audit.stdout)

    def test_scaffold_rejects_invalid_and_reserved_room_names(self) -> None:
        with tempfile.TemporaryDirectory(prefix="idc-icm-invalid-") as temporary:
            for bad_name in ("-rf", "../etc", "a/b", "room.md", "inbox", "evidence", "rooms"):
                workspace = Path(temporary) / f"bad-{abs(hash(bad_name))}"
                result = run_bash(SCAFFOLD_SH, workspace, bad_name)
                self.assertNotEqual(result.returncode, 0, f"expected rejection for {bad_name!r}")
                self.assertFalse(workspace.exists())

    def test_audit_catches_broken_native_pointers_and_unmapped_files(self) -> None:
        with tempfile.TemporaryDirectory(prefix="idc-icm-drift-") as temporary:
            workspace = Path(temporary) / "drift"
            scaffold = run_bash(SCAFFOLD_SH, workspace, "writing")
            self.assertEqual(scaffold.returncode, 0, scaffold.stderr or scaffold.stdout)

            # 1. Missing AGENTS.md referenced by @AGENTS.md and @./AGENTS.md must fail red.
            agents_backup = (workspace / "AGENTS.md").read_text(encoding="utf-8")
            (workspace / "AGENTS.md").unlink()
            missing_target = run_bash(AUDIT_SH, workspace)
            self.assertEqual(missing_target.returncode, 1, missing_target.stdout)
            self.assertIn("MISSING: AGENTS.md", missing_target.stdout)
            (workspace / "AGENTS.md").write_text(agents_backup, encoding="utf-8")

            # 2. Broken @./MISSING.md pointer in GEMINI.md without trailing newline must fail red.
            (workspace / "CLAUDE.md").write_text("@AGENTS.md", encoding="utf-8")
            (workspace / "GEMINI.md").write_text("@./MISSING.md", encoding="utf-8")
            broken_gemini = run_bash(AUDIT_SH, workspace)
            self.assertEqual(broken_gemini.returncode, 1, broken_gemini.stdout)
            self.assertIn("MISSING: MISSING.md", broken_gemini.stdout)
            (workspace / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")
            (workspace / "GEMINI.md").write_text("@./AGENTS.md\n", encoding="utf-8")

            # 3. Unmapped top-level markdown and unmapped room must be caught as blind spots.
            (workspace / "ORPHAN.md").write_text("# Orphan\n", encoding="utf-8")
            (workspace / "rooms" / "shadow").mkdir(parents=True)
            (workspace / "rooms" / "shadow" / "CONTEXT.md").write_text("# Shadow\n", encoding="utf-8")
            blind = run_bash(AUDIT_SH, workspace)
            self.assertEqual(blind.returncode, 1, blind.stdout)
            self.assertIn("UNMAPPED: ORPHAN.md", blind.stdout)
            self.assertIn("UNMAPPED: rooms/shadow/CONTEXT.md", blind.stdout)
            (workspace / "ORPHAN.md").unlink()
            shutil.rmtree(workspace / "rooms" / "shadow")

            # 4. Emails and @mentions in AGENTS.md must not trigger false broken claims.
            (workspace / "AGENTS.md").write_text(
                agents_backup + "\nContact: owner@example.com or @verifier for reviews.\n",
                encoding="utf-8",
            )
            clean_again = run_bash(AUDIT_SH, workspace)
            self.assertEqual(clean_again.returncode, 0, clean_again.stdout)
            self.assertIn("CLEAN", clean_again.stdout)


if __name__ == "__main__":
    unittest.main()
