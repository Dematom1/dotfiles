#!/usr/bin/env python3
"""Requirement: ls, ll and tree use eza at a terminal and the plain command
otherwise, so that a listing run by an agent never waits on its input.

Runs the generated .zshrc with the generated package set in a scratch HOME.
"""

import os
import pty
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HANG_SECONDS = 20
GENERATED = f"""
  let
    system = (builtins.getFlake "git+{REPO.as_uri()}").darwinConfigurations.personal;
    home = system.config.home-manager.users.laszlohoranszky;
    installed = name: system.pkgs.lib.findFirst (p: (p.pname or "") == name)
      (throw "${{name}} is not in home.packages") home.home.packages;
  in system.pkgs.linkFarm "listing-aliases" {{
    zshrc = home.home.file.".zshrc".source;
    zshenv = home.home.file.".zshenv".source;
    eza = installed "eza";
    tree = installed "tree";
  }}
"""


class ListingAliases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        home = Path(scratch.name)
        (home / "Code").mkdir()
        (home / "Code/dotfiles").symlink_to(REPO)
        generated = subprocess.run(
            ["nix", "build", "--impure", "--no-link", "--print-out-paths", "--expr", GENERATED],
            check=True, stdout=subprocess.PIPE, text=True,
        ).stdout.strip()
        (home / ".zshrc").symlink_to(f"{generated}/zshrc")
        (home / ".zshenv").symlink_to(f"{generated}/zshenv")
        cls.tools = f"{generated}/eza/bin:{generated}/tree/bin"
        cls.folder = home / "listed"
        (cls.folder / "nested").mkdir(parents=True)
        (cls.folder / "nested/inner.txt").touch()
        (cls.folder / "outer.txt").touch()
        cls.env = {
            "HOME": str(home),
            "ZDOTDIR": str(home),
            "USER": "laszlohoranszky",
            "TERM": "xterm-256color",
            "LANG": "en_US.UTF-8",
            "PATH": f"{cls.tools}:/usr/bin:/bin",
            "SKETCHYBAR_PWD_FILE": str(home / "sketchybar_pwd"),
        }

    def run_with(self, stdin, *command):
        return subprocess.run(
            command, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, cwd=self.folder, env=self.env, timeout=HANG_SECONDS,
        )

    def typed(self, stdin, line):
        # /etc/zshenv replaces PATH, so the generated packages go back in front.
        return self.run_with(
            stdin, "zsh", "-dic", f'PATH="{self.tools}:$PATH"; {line}'
        ).stdout

    def assert_plain_listing(self, stdin):
        for typed, plain in (
            ("ls", ["ls"]),
            ("ll", ["ls", "-la"]),
            ("tree", ["tree"]),
        ):
            with self.subTest(typed):
                expected = self.run_with(subprocess.DEVNULL, *plain).stdout
                self.assertIn("outer.txt", expected)
                self.assertEqual(self.typed(stdin, typed), expected)

    def test_open_pipe_lists_with_the_plain_command(self):
        reader, writer = os.pipe()
        self.addCleanup(os.close, reader)
        self.addCleanup(os.close, writer)
        self.assert_plain_listing(reader)

    def test_empty_input_lists_with_the_plain_command(self):
        self.assert_plain_listing(subprocess.DEVNULL)

    def test_terminal_lists_with_eza_and_icons(self):
        controller, terminal = pty.openpty()
        self.addCleanup(os.close, controller)
        self.addCleanup(os.close, terminal)
        for typed, eza in (
            ("ls", ["eza", "--icons=always"]),
            ("ll", ["eza", "-la", "--icons=always"]),
            ("tree", ["eza", "--tree", "--icons=always"]),
        ):
            with self.subTest(typed):
                expected = self.run_with(terminal, *eza).stdout
                self.assertIn("outer.txt", expected)
                self.assertEqual(self.typed(terminal, typed), expected)


if __name__ == "__main__":
    unittest.main()
