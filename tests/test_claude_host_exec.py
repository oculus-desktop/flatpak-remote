"""The host-exec helper of the Claude app (apps/overlays/_shared/oculus-host-exec).

flatpak-spawn is replaced by a script that records what it was asked to run, so the tests check the request the helper
makes to the Flatpak portal without a Flatpak sandbox.
"""
import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HELPER = ROOT / "apps" / "overlays" / "_shared" / "oculus-host-exec"

FAKE_SPAWN = """#!/bin/sh
# Stand-in for flatpak-spawn: the login-shell query answers, anything else is recorded one argument per line
case "$*" in
    *getent*) printf '%s\\n' "${FAKE_LOGIN_SHELL:-/bin/bash}"; exit 0 ;;
esac
printf '%s\\n' "$@" > "$FAKE_SPAWN_LOG"
"""


class HostExecTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        spawn = self.bin / "flatpak-spawn"
        spawn.write_text(FAKE_SPAWN)
        spawn.chmod(0o755)
        for name in ("oculus-host-bash", "oculus-host-zsh", "git", "oculus-host", "oculus-host-shell", "oculus-host-exec"):
            (self.bin / name).symlink_to(HELPER)
        self.log = self.tmp / "spawn.log"
        self.info = self.tmp / "flatpak-info"
        self.info.write_text("[Session Bus Policy]\norg.freedesktop.Flatpak=talk\n")

    def run_helper(self, name, *args, env=None, cwd=None, talk=True):
        if not talk:
            self.info.write_text("[Session Bus Policy]\norg.freedesktop.portal.Desktop=talk\n")
        full = {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "HOME": "/home/tester",
            "OCULUS_FLATPAK_INFO": str(self.info),
            "FAKE_SPAWN_LOG": str(self.log),
            "FLATPAK_ID": "com.anthropic.ClaudeDesktop",
            **(env or {}),
        }
        return subprocess.run([str(self.bin / name), *args], env=full, cwd=cwd or str(self.tmp),
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)

    def spawned(self):
        return self.log.read_text().splitlines()

    def test_git_runs_on_the_host_in_the_same_directory_with_its_arguments(self):
        proc = self.run_helper("git", "status", "--porcelain", env={"GIT_INDEX_FILE": "/home/tester/idx"}, cwd=str(ROOT))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = self.spawned()
        self.assertEqual(lines[:3], ["--host", "--watch-bus", f"--directory={ROOT}"])
        self.assertIn("--env=GIT_INDEX_FILE=/home/tester/idx", lines)
        self.assertEqual(lines[-3:], ["git", "status", "--porcelain"])

    def test_sandbox_specific_variables_are_not_sent_to_the_host(self):
        env = {"XDG_RUNTIME_DIR": "/run/user/1000", "LD_PRELOAD": "/app/lib/x.so", "ZYPAK_LD_PRELOAD": "x",
               "SSH_AUTH_SOCK": "/run/flatpak/ssh-auth", "ELECTRON_RUN_AS_NODE": "1", "WAYLAND_DISPLAY": "wayland-0",
               "FLATPAK_ID": "x", "NODE_OPTIONS": "--require /app/x.js", "ANTHROPIC_API_KEY": "k", "TERM": "xterm",
               "TMPDIR": "/run/user/1000/app/com.anthropic.ClaudeDesktop", "CLAUDE_CODE_ENTRYPOINT": "claude-desktop"}
        self.run_helper("git", "log", env=env)
        sent = {line.split("=", 2)[1] for line in self.spawned() if line.startswith("--env=")}
        for name in ("XDG_RUNTIME_DIR", "LD_PRELOAD", "ZYPAK_LD_PRELOAD", "SSH_AUTH_SOCK", "ELECTRON_RUN_AS_NODE",
                     "WAYLAND_DISPLAY", "FLATPAK_ID", "NODE_OPTIONS", "PATH", "HOME"):
            self.assertNotIn(name, sent)
        for name in ("ANTHROPIC_API_KEY", "TERM", "TMPDIR", "CLAUDE_CODE_ENTRYPOINT"):
            self.assertIn(name, sent)

    def test_values_with_spaces_and_equals_signs_arrive_whole(self):
        self.run_helper("git", "x", env={"GIT_CONFIG_PARAMETERS": "'a=b c'"})
        self.assertIn("--env=GIT_CONFIG_PARAMETERS='a=b c'", self.spawned())

    def test_the_shell_is_resolved_on_the_host_and_gets_the_apps_arguments(self):
        self.run_helper("oculus-host-bash", "-c", "-l", "echo $HOME && pwd -P >| /x")
        lines = self.spawned()
        # host: sh -c '<resolve the host's bash and exec it>' oculus-host-exec bash <the app's arguments>
        self.assertEqual(lines[-5:], ["bash", "", "-c", "-l", "echo $HOME && pwd -P >| /x"])  # "" = no relay (no terminal)
        script_start = lines.index("sh")
        self.assertEqual(lines[script_start + 1], "-c")
        self.assertIn('exec "$sh" "$@"', "\n".join(lines[script_start + 2:-5]))

    def test_code_terminal_gets_the_login_shell_whatever_it_is(self):
        self.run_helper("oculus-host-shell", env={"FAKE_LOGIN_SHELL": "/usr/bin/fish"})
        self.assertEqual(self.spawned()[-2:], ["/usr/bin/fish", ""])

    def test_zsh_name_asks_for_the_hosts_zsh(self):
        self.run_helper("oculus-host-zsh", "-c", "true")
        lines = self.spawned()
        self.assertEqual(lines[lines.index("oculus-host-exec") + 1], "zsh")

    def test_a_working_directory_only_the_sandbox_has_becomes_home(self):
        for cwd in ("/usr/share", "/tmp", "/tmp/x" if os.path.isdir("/tmp/x") else "/tmp"):
            self.run_helper("git", "status", cwd=cwd)
            self.assertIn("--directory=/home/tester", self.spawned(), cwd)

    def test_without_the_portal_permission_git_fails_clearly_and_the_shell_stays_in_the_sandbox(self):
        proc = self.run_helper("git", "status", talk=False)
        self.assertEqual(proc.returncode, 127)
        self.assertIn("not available inside the sandbox", proc.stderr)
        self.assertFalse(self.log.exists())
        proc = self.run_helper("oculus-host-bash", "-c", "echo local", talk=False)
        self.assertEqual((proc.returncode, proc.stdout.strip()), (0, "local"))
        self.assertFalse(self.log.exists())

    def test_the_opt_out_variable_wins_over_the_permission(self):
        proc = self.run_helper("oculus-host-bash", "-c", "echo local", env={"OCULUS_CLAUDE_SANDBOXED": "1"})
        self.assertEqual((proc.returncode, proc.stdout.strip()), (0, "local"))
        self.assertFalse(self.log.exists())
        self.assertEqual(self.run_helper("oculus-host-exec", "setup", env={"OCULUS_CLAUDE_SANDBOXED": "1"}).stdout, "")

    def test_every_opt_out_variable_keeps_the_shell_in_the_sandbox(self):
        for name in ("OCULUS_HOST_EXEC=0", "OCULUS_CODE_SANDBOXED=1"):
            key, value = name.split("=")
            proc = self.run_helper("oculus-host-bash", "-c", "echo local", env={key: value})
            self.assertEqual((proc.returncode, proc.stdout.strip()), (0, "local"), name)
            self.assertFalse(self.log.exists(), name)

    def test_oculus_host_runs_any_program_on_the_host(self):
        proc = self.run_helper("oculus-host", "podman", "ps", "-a", cwd=str(ROOT))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = self.spawned()
        self.assertEqual(lines[:3], ["--host", "--watch-bus", f"--directory={ROOT}"])
        self.assertEqual(lines[-3:], ["podman", "ps", "-a"])

    def test_oculus_host_needs_a_program_and_the_permission(self):
        self.assertEqual(self.run_helper("oculus-host").returncode, 2)
        proc = self.run_helper("oculus-host", "podman", talk=False)
        self.assertEqual(proc.returncode, 127)
        self.assertIn("not available inside the sandbox", proc.stderr)

    def test_setup_prints_nothing_without_the_permission(self):
        self.assertEqual(self.run_helper("oculus-host-exec", "setup", talk=False).stdout, "")

    def test_setup_picks_the_name_matching_the_hosts_login_shell(self):
        for login, expected in (("/usr/bin/zsh", "zsh"), ("/bin/bash", "bash"), ("/usr/bin/fish", "bash"), ("", "bash")):
            out = self.run_helper("oculus-host-exec", "setup", env={"FAKE_LOGIN_SHELL": login}).stdout
            self.assertEqual(out, f"export SHELL=/app/bin/oculus-host-{expected}\nexport CLAUDE_CODE_SHELL=$SHELL\n", login)

    def test_setup_output_can_be_eval_ed(self):
        out = self.run_helper("oculus-host-exec", "setup").stdout
        proc = subprocess.run(["sh", "-c", f'eval "$1"; echo "$SHELL|$CLAUDE_CODE_SHELL"', "sh", out],
                              capture_output=True, text=True)
        self.assertEqual(proc.stdout.strip(), "/app/bin/oculus-host-bash|/app/bin/oculus-host-bash")

    def test_setup_for_antigravity_exports_only_the_shell(self):
        out = self.run_helper("oculus-host-exec", "setup", "antigravity").stdout
        self.assertEqual(out, "export SHELL=/app/bin/oculus-host-bash\n")
        self.assertEqual(self.run_helper("oculus-host-exec", "setup", "antigravity", talk=False).stdout, "")

    def test_a_command_running_a_program_of_the_app_stays_in_the_sandbox(self):
        # VS Code resolves the shell environment with `$SHELL -i -l -c '"/app/extra/.../antigravity-ide" -p ...'`
        proc = self.run_helper("oculus-host-bash", "-i", "-l", "-c", "'/app/extra/x/ide' -p 1; true")
        self.assertFalse(self.log.exists(), "must not spawn on the host")
        proc = self.run_helper("oculus-host-bash", "-c", "echo hi")
        self.assertIn("--host", self.spawned())

    def test_a_terminal_runs_the_host_shell_under_the_pty_relay(self):
        import pty
        master, slave = pty.openpty()
        try:
            env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": "/home/tester", "OCULUS_FLATPAK_INFO": str(self.info),
                   "FAKE_SPAWN_LOG": str(self.log)}
            subprocess.run([str(self.bin / "oculus-host-bash"), "-i"], env=env, stdin=slave, stdout=slave, stderr=slave)
        finally:
            os.close(master)
            os.close(slave)
        lines = self.spawned()
        self.assertTrue(any('exec python3 -c "$relay"' in line for line in lines))
        self.assertTrue(any("pty.fork" in line for line in lines))   # the relay itself is the argument

    def test_without_a_terminal_there_is_no_relay(self):
        self.run_helper("oculus-host-bash", "-c", "echo hi")
        self.assertFalse(any("pty.fork" in line for line in self.spawned()))

    def test_the_relay_can_be_turned_off(self):
        import pty
        master, slave = pty.openpty()
        try:
            env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": "/home/tester", "OCULUS_FLATPAK_INFO": str(self.info),
                   "FAKE_SPAWN_LOG": str(self.log), "OCULUS_HOST_PTY": "0"}
            subprocess.run([str(self.bin / "oculus-host-bash"), "-i"], env=env, stdin=slave, stdout=slave, stderr=slave)
        finally:
            os.close(master)
            os.close(slave)
        self.assertFalse(any("pty.fork" in line for line in self.spawned()))

    def test_setup_rejects_an_unknown_app(self):
        self.assertEqual(self.run_helper("oculus-host-exec", "setup", "nope").returncode, 2)

    def test_the_shell_names_contain_bash_or_zsh_as_the_claude_cli_requires(self):
        # The CLI ignores a CLAUDE_CODE_SHELL / SHELL that does not contain "bash" or "zsh"
        text = HELPER.read_text()
        self.assertIn("oculus-host-bash)", text)
        self.assertIn("oculus-host-zsh)", text)

    def test_posix_sh_syntax(self):
        subprocess.run(["bash", "--posix", "-n", str(HELPER)], check=True)


if __name__ == "__main__":
    unittest.main()
