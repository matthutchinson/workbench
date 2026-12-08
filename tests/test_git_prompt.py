#!/usr/bin/env python3
"""Run with python3 -m unittest discover -s tests -v (stdlib only).

Fixtures share existing workbench Git objects; tests never create unsigned commits,
change the real checkout, or connect to the user's tmux server.
"""
import os
from pathlib import Path
import pty
import re
import select
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
ZSH = shutil.which("zsh")
GIT = shutil.which("git")
VCS = ROOT / "zsh/vcs_info"

PRELUDE = r'''
source "$VCS_FILE"
zmodload zsh/zselect
COLUMNS=160
margin-set
pump() {
  local i
  for i in {1..100}; do
    [[ -z $_vcs_fd ]] && return 0
    zselect -t 10 -r "$_vcs_fd"
    _vcs_ready "$_vcs_fd"
  done
  print -u2 -- 'worker timed out'
  _vcs_stop
  return 1
}
collect() {
  _vcs_invalidate
  update-vcs-info
  pump
}
'''


class GitPromptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="workbench-prompt-test-")
        cls.base = Path(cls.temp.name)
        cls.repo = cls.base / "repo"
        cls.env = os.environ.copy()
        for name in ("TMUX", "TMUX_PANE", "BR", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
            cls.env.pop(name, None)
        template = cls.base / "empty-git-template"
        template.mkdir()
        # User Git templates can run background ctags hooks on every checkout.
        # Keep these fixture repositories independent of machine configuration.
        cls.env.update(VCS_FILE=str(VCS), WORKBENCH=str(ROOT), GIT_OPTIONAL_LOCKS="0",
                       GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                       GIT_TEMPLATE_DIR=str(template))
        subprocess.run([GIT, "clone", "--quiet", "--shared", "--no-checkout", str(ROOT), str(cls.repo)],
                       env=cls.env, check=True)
        cls.git("switch", "--quiet", "main")

    @classmethod
    def tearDownClass(cls):
        subprocess.run([GIT, "fsmonitor--daemon", "stop"], cwd=cls.repo, env=cls.env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.temp.cleanup()

    @classmethod
    def git(cls, *args, data=None):
        return subprocess.run([GIT, *args], cwd=cls.repo, env=cls.env, check=True,
                              input=data, capture_output=True, text=True).stdout.strip()

    def setUp(self):
        self.reset_repository()

    def reset_repository(self):
        for name in ("rebase-merge", "MERGE_HEAD", "MERGE_MSG"):
            path = self.repo / ".git" / name
            if path.is_dir():
                shutil.rmtree(path)
            elif path.exists():
                path.unlink()
        self.git("reset", "--hard", "origin/main")
        self.git("clean", "-fd")
        self.git("switch", "--quiet", "main")

    def shell(self, script, *, cwd=None, env=None):
        result = subprocess.run([ZSH, "-dfc", PRELUDE + script], cwd=cwd or self.repo,
                                env=env or self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(result.stderr, "", result.stderr)
        return result.stdout

    def operation_fixture(self, operation):
        # Model paused operations without rewriting or creating any commits.
        metadata = self.repo / ".git"
        if operation == "rebase":
            head = self.git("rev-parse", "HEAD")
            self.git("switch", "--quiet", "--detach", head)
            directory = metadata / "rebase-merge"
            directory.mkdir()
            for name, value in {"interactive": "", "head-name": "refs/heads/main\n",
                                "onto": head + "\n", "orig-head": head + "\n",
                                "done": "", "git-rebase-todo": ""}.items():
                (directory / name).write_text(value)
        else:
            self.assertEqual(operation, "merge")
            (metadata / "MERGE_HEAD").write_text(self.git("rev-parse", "HEAD~1") + "\n")
            (metadata / "MERGE_MSG").write_text("Merge fixture\n")

    def conflict_fixture(self, code):
        stages = {"DD": [1], "AU": [2], "UD": [1, 2], "UA": [3],
                  "DU": [1, 3], "AA": [2, 3], "UU": [1, 2, 3]}[code]
        blobs = [self.git("hash-object", "-w", "--stdin", data=text + "\n")
                 for text in ("base", "ours", "theirs")]
        index = "0 " + "0" * 40 + "\tREADME.md\n"
        index += "".join(f"100644 {blobs[stage-1]} {stage}\tREADME.md\n" for stage in stages)
        self.git("update-index", "--index-info", data=index)
        (self.repo / "README.md").write_text("<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> incoming\n")
        self.assertIn(f"{code} README.md", self.git("status", "--porcelain").splitlines())

    def tmux_cells(self):
        # Select tmux formatting without publishing anything to a tmux server.
        output = self.shell('vcs_info; tmux-format-status "$vcs_info_msg_0_"',
                            env=dict(self.env, TMUX="fixture-only"))
        foreground, background = 238, 233
        cells = []
        for token in re.split(r"(#\[[^]]*\])", output):
            if token.startswith("#["):
                for setting in token[2:-1].split(","):
                    if setting == "default":
                        foreground, background = 238, 233
                    elif setting.startswith("fg=colour"):
                        foreground = int(setting[9:])
                    elif setting.startswith("bg=colour"):
                        background = int(setting[9:])
            else:
                cells.extend((character, foreground, background) for character in token)
        return cells

    def assert_tmux_joins(self, cells):
        # The session segment immediately before Git uses background colour234.
        previous_background = 234
        for character, foreground, background in cells:
            if character == "":
                self.assertEqual(foreground, previous_background, cells)
            previous_background = background

    def test_clean_dirty_staged_untracked_and_rename(self):
        clean = self.shell('collect; print -r -- "$vcs_info_msg_0_"')
        self.assertIn("main", clean)
        self.assertNotIn("", clean)
        readme = self.repo / "README.md"
        readme.write_text(readme.read_text() + "\nstaged\n")
        self.git("add", "README.md")
        readme.write_text(readme.read_text() + "\nunstaged\n")
        (self.repo / "untracked with spaces").write_text("new\n")
        dirty = self.shell('collect; print -r -- "$vcs_info_msg_0_"')
        for icon in ("", "", ""):
            self.assertIn(icon, dirty)
        self.git("reset", "--hard", "HEAD")
        self.git("mv", "README.md", "RENAMED.md")
        renamed = self.shell('collect; print -r -- "$vcs_info_msg_0_"')
        self.assertIn("→", renamed)
        self.assertIn("", renamed)

    def test_clean_operation_separators_match_preceding_segment(self):
        for operation, icon in (("rebase", "⤵"), ("merge", "⇓")):
            with self.subTest(operation=operation):
                self.reset_repository()
                self.operation_fixture(operation)
                cells = self.tmux_cells()
                self.assertIn(icon, [character for character, _, _ in cells])
                self.assert_tmux_joins(cells)

    def test_all_conflicts_take_priority_over_untracked_files(self):
        self.operation_fixture("rebase")
        (self.repo / "untracked.txt").write_text("new\n")
        for code in ("DD", "AU", "UD", "UA", "DU", "AA", "UU"):
            with self.subTest(code=code):
                self.conflict_fixture(code)
                cells = self.tmux_cells()
                self.assertEqual([cell for cell in cells if cell[0] == "!"], [("!", 15, 1)])
                self.assertIn(("", 15, 1), cells)
                self.assertFalse(any(character in ("", "", "✘") for character, _, _ in cells))
                self.assert_tmux_joins(cells)

    def test_resolving_merge_conflict_restores_staged_indicator(self):
        self.operation_fixture("merge")
        self.conflict_fixture("UU")
        self.assertIn(("!", 15, 1), self.tmux_cells())
        (self.repo / "README.md").write_text("resolved\n")
        self.git("add", "README.md")
        cells = self.tmux_cells()
        self.assertNotIn("!", [character for character, _, _ in cells])
        self.assertIn(("", 0, 137), cells)
        self.assert_tmux_joins(cells)

    def test_outside_repo_and_unborn_branch(self):
        outside = self.base / "outside"
        outside.mkdir(exist_ok=True)
        self.assertEqual(self.shell('collect; print -rn -- "$vcs_info_msg_0_"', cwd=outside), "")
        unborn = self.base / "unborn"
        subprocess.run([GIT, "init", "--quiet", "--initial-branch=empty", str(unborn)],
                       env=self.env, check=True)
        output = self.shell('collect; print -r -- "$vcs_info_msg_0_"', cwd=unborn)
        self.assertIn("empty", output)
        subprocess.run([GIT, "fsmonitor--daemon", "stop"], cwd=unborn, env=self.env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def test_commit_timestamp_cached_until_head_changes(self):
        bindir = self.base / "bin"
        bindir.mkdir(exist_ok=True)
        counter = self.base / "git-calls"
        counter.write_text("")
        wrapper = bindir / "git"
        wrapper.write_text('#!/bin/sh\nprintf "%s\\n" "$1" >> "$GIT_CALLS"\nexec "$REAL_GIT" "$@"\n')
        wrapper.chmod(0o755)
        env = dict(self.env, PATH=f"{bindir}:{self.env['PATH']}", GIT_CALLS=str(counter), REAL_GIT=GIT)
        self.shell(r'''
collect
collect
command git switch --quiet --detach HEAD~1
collect
''', env=env)
        self.assertEqual(counter.read_text().splitlines().count("log"), 2)

    def test_fragmented_result_never_blocks_zle(self):
        output = self.shell(r'''
_vcs_collect() {
  print -rn -- "$_vcs_generation"$'\0'
  sleep 0.3
  print -rn -- "${(q)PWD}"$'\0'"oid"$'\0'"123"$'\0'"finished"$'\0'
}
start=$EPOCHREALTIME
update-vcs-info
printf 'start=%.4f\n' "$(( EPOCHREALTIME - start ))"
zselect -t 100 -r "$_vcs_fd"
start=$EPOCHREALTIME
_vcs_ready "$_vcs_fd"
printf 'partial=%.4f\n' "$(( EPOCHREALTIME - start ))"
[[ -n $_vcs_fd ]] || exit 1
pump
print -r -- "$vcs_info_msg_0_"
''')
        times = [float(line.split("=")[1]) for line in output.splitlines() if "=" in line]
        self.assertTrue(all(t < 0.15 for t in times), output)
        self.assertIn("finished", output)

    def test_stale_generation_and_directory_results_are_discarded(self):
        output = self.shell(r'''
_vcs_collect() {
  sleep 0.1
  print -rn -- "$_vcs_generation"$'\0'"${(q)PWD}"$'\0\0\0'"stale"$'\0'
}
update-vcs-info
(( ++_vcs_generation ))
pump
[[ -z $vcs_info_msg_0_ ]] || exit 1
update-vcs-info
# Directly changing PWD bypasses chpwd for this explicit callback guard test.
PWD=/not-the-original-directory
pump
[[ -z $vcs_info_msg_0_ ]] || exit 1
print ok
''')
        self.assertEqual(output, "ok\n")

    def test_cancellation_reload_failure_and_coalescing(self):
        output = self.shell(r'''
_vcs_collect() { sleep 1; }
update-vcs-info
first_fd=$_vcs_fd
update-vcs-info
[[ $_vcs_fd == $first_fd ]] || exit 1
_vcs_invalidate
[[ -z $_vcs_fd ]] || exit 1
zpty -t workbench-vcs 2>/dev/null && exit 1
update-vcs-info
source "$VCS_FILE"
[[ -z $_vcs_fd ]] || exit 1
[[ ${(M)#precmd_functions:#update-vcs-info} == 1 ]] || exit 1
_vcs_collect() { return 1; }
update-vcs-info
pump
[[ -z $_vcs_fd ]] || exit 1
print ok
''')
        self.assertEqual(output, "ok\n")

    def test_scmpuff_host_and_executable_guard(self):
        installed = self.base / "scmpuff-installed"
        absent = self.base / "scmpuff-absent"
        installed.mkdir()
        absent.mkdir()
        executable = installed / "scmpuff"
        executable.write_text("#!/bin/sh\nprintf '%s\n' 'SCMPUFF_INIT_SEEN=yes' 'scmpuff_status() { :; }'\n")
        executable.chmod(0o755)
        for host in ("dagobah", "dagobah-laptop", "work-laptop"):
            for present in (True, False):
                with self.subTest(host=host, present=present):
                    env = dict(self.env, PATH=str(installed if present else absent),
                               TEST_HOST=host, TEST_PRESENT=str(int(present)))
                    output = self.shell(r'''
HOSTNAME=$TEST_HOST
unset SCMPUFF_INIT_SEEN
unsetopt HASH_CMDS
# A function with the same name must not count as an installed executable.
if [[ $TEST_PRESENT == 0 ]]; then
  scmpuff() { print -r -- "SCMPUFF_INIT_SEEN=wrong"; }
fi
source "$WORKBENCH/zsh/git"
print -r -- "${SCMPUFF_INIT_SEEN-no}|${aliases[gs]-missing}"
''', env=env)
                    expected = "yes|scmpuff_status\n" if host.startswith("dagobah") and present else "no|git status\n"
                    self.assertEqual(output, expected)

    def test_branch_helpers_ignore_stale_br_and_refuse_detached_head(self):
        output = self.shell(r'''
HOSTNAME=not-dagobah
source "$WORKBENCH/zsh/git"
source "$WORKBENCH/zsh/fzf"
BR=stale-branch
[[ $(git_current_branch) == main ]] || exit 1
glook() { print -r -- "glook:$*"; }
glm
command git switch --quiet -c prompt-other
glm
command git switch --quiet --detach
glm && exit 1
gg && exit 1
print ok
''')
        self.assertIn("glook:\nglook:main..prompt-other\nok", output)

    def test_path_cache_survives_prompt_command_substitutions(self):
        output = self.shell(r'''
source "$WORKBENCH/zsh/prompt"
WORLDPATH_DIRS=()
_prompt_update_path
cached=$_prompt_path_text
# A cached result survives repeated RPROMPT-style subshell invocations.
[[ $(current_prompt_path) == $cached ]] || exit 1
[[ $(current_prompt_path) == $cached ]] || exit 1
[[ $_prompt_path_pwd == $PWD ]] || exit 1
cd /
_prompt_update_path
[[ $_prompt_path_text == / ]] || exit 1
print ok
''')
        self.assertEqual(output, "ok\n")

    def test_prompt_treats_branch_metacharacters_as_data(self):
        self.git("switch", "--quiet", "-c", "%F{red}literal")
        displayed = self.shell('collect; print -P -- "$vcs_info_msg_0_"')
        self.assertIn("%F{red}literal", displayed)
        self.git("switch", "--quiet", "-c", "$(touch${IFS}pwn)")
        self.shell('collect; print -P -- "$vcs_info_msg_0_"')
        self.assertFalse((self.repo / "pwn").exists())

    def test_worker_transport_handles_newline_in_directory(self):
        directory = self.base / "directory with\na newline"
        directory.mkdir(exist_ok=True)
        output = self.shell(r'''
_vcs_collect() {
  print -rn -- "$_vcs_generation"$'\0'"${(q)PWD}"$'\0\0\0'"safe"$'\0'
}
collect
print -r -- "$vcs_info_msg_0_"
''', cwd=directory)
        self.assertEqual(output, "safe\n")

    def test_worldpath_runs_once_per_directory_not_per_redraw(self):
        bindir = self.base / "path-bin"
        bindir.mkdir(exist_ok=True)
        counter = self.base / "worldpath-calls"
        counter.write_text("")
        helper = bindir / "worldpath"
        helper.write_text('#!/bin/sh\necho called >> "$PATH_CALLS"\nprintf "\\033[32m//fake\\033[0m\\n"\n')
        helper.chmod(0o755)
        env = dict(self.env, PATH=f"{bindir}:{self.env['PATH']}", PATH_CALLS=str(counter))
        output = self.shell(r'''
source "$WORKBENCH/zsh/prompt"
WORLDPATH_DIRS=("$PWD")
_prompt_update_path
for i in {1..3}; do
  print -r -- "$(current_prompt_path)"
done
''', env=env)
        self.assertEqual(output, "//fake\n" * 3)
        self.assertEqual(counter.read_text(), "called\n")

    def test_tmux_result_targets_originating_pane(self):
        if not shutil.which("tmux"):
            self.skipTest("tmux not installed")
        socket = str(self.base / "tmux.sock")
        def tmux(*args):
            return subprocess.run(["tmux", "-S", socket, *args], check=True, env=self.env,
                                  capture_output=True, text=True).stdout.strip()
        try:
            tmux("-f", "/dev/null", "new-session", "-d", "-s", "prompt-test", "sleep 60")
            pane_a = tmux("display-message", "-p", "#{pane_id}")
            pane_b = tmux("split-window", "-h", "-P", "-F", "#{pane_id}", "sleep 60")
            tmux("set-window-option", "status-left", "LEGACY-SESSION-OVERRIDE")
            tmux("source-file", str(ROOT / "tmux/theme.tmux"))
            tmux("set-option", "-p", "-t", pane_b, "@workbench_vcs", "OTHER-PANE")
            env = dict(self.env, TMUX=f"{socket},1,0", TMUX_PANE=pane_a)
            self.shell('collect', env=env)
            self.assertIn("main", tmux("show-options", "-pv", "-t", pane_a, "@workbench_vcs"))
            self.assertEqual(tmux("show-options", "-pv", "-t", pane_b, "@workbench_vcs"), "OTHER-PANE")
            self.assertIn("OTHER-PANE", tmux("display-message", "-p", "-t", pane_b, "#{E:status-left}"))
        finally:
            subprocess.run(["tmux", "-S", socket, "kill-server"], env=self.env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def test_actual_zle_refresh_preserves_typed_input(self):
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(self.repo)
            os.execvpe(ZSH, [ZSH, "-dfi"], dict(self.env, TERM="xterm-256color"))
        received = b""
        def wait_for(needle, timeout=5):
            nonlocal received
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                ready, _, _ = select.select([fd], [], [], 0.1)
                if ready:
                    received += os.read(fd, 65536)
                    if needle in received:
                        return
            self.fail(f"did not see {needle!r}: {received[-3000:]!r}")
        try:
            setup = (f"source {VCS}; PROMPT='READY> '; RPROMPT='${{vcs_info_msg_0_}}'; "
                     "setopt PROMPT_SUBST; COLUMNS=160; "
                     "_vcs_collect() { sleep 0.4; print -rn -- "
                     "\"$_vcs_generation\"$'\\0'\"${(q)PWD}\"$'\\0\\0\\0'\"ASYNC-DONE\"$'\\0'; }\n")
            setup_file = self.base / "interactive-setup.zsh"
            setup_file.write_text(setup)
            # Echoed setup code must not satisfy the markers we're waiting for.
            os.write(fd, f"source {setup_file}\n".encode())
            wait_for(b"READY> ")
            received = b""
            os.write(fd, b"printf 'INPUT-PRESERVED\\n'")
            wait_for(b"ASYNC-DONE")
            os.write(fd, b"\n")
            wait_for(b"\r\nINPUT-PRESERVED\r\n")
        finally:
            os.write(fd, b"\x03exit\n")
            time.sleep(0.1)
            # Interactive zsh can ignore SIGTERM. Bound cleanup even on failure.
            if os.waitpid(pid, os.WNOHANG)[0] == 0:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
            os.close(fd)


if __name__ == "__main__":
    unittest.main()
