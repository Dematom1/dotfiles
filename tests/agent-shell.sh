#!/usr/bin/env bash
# Agents replay the aliases and options of ~/.zshrc in every command, so the shell a coding
# agent gets must behave like plain zsh. Guards the "Agent shells" block of zsh/init.zsh
# with the commands that failed in real sessions.
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

# The generated ~/.zshrc defines these aliases first and sources zsh/init.zsh last.
{
  sed -n '/shellAliases = {/,/};/p' "$repo/home.nix" | sed -nE 's/^ *"?([^" =]+)"? *= "(.*)";.*/alias -- \1="\2"/p'
  echo 'alias -- g=git'
  echo "source '$repo/zsh/init.zsh'"
} > "$tmp/.zshrc"
grep -q '^alias -- ls=' "$tmp/.zshrc" || fail "no ls alias read from home.nix"

mkdir "$tmp/files"
echo needle > "$tmp/files/one.txt"
touch -t 202601010000 "$tmp/files/old.txt"

# in_shell AGENT COMMAND: what the command prints after the profile was read.
# shellcheck disable=SC2016  # the inner shell expands these
in_shell() {
  (cd "$tmp/files" && env -u CLAUDECODE -u AI_AGENT ${1:+CLAUDECODE=1} HOME="$tmp" \
    zsh -fc 'source "$HOME/.zshrc" >/dev/null 2>&1; eval "$1"' zsh "$2" < /dev/null 2>&1) || true
}

[[ $(in_shell "" "alias ls") == *eza* ]] || fail "a person's shell lost its ls alias"

[[ $(in_shell agent "ls") == $'old.txt\none.txt' ]] || fail "ls without a terminal: $(in_shell agent ls)"
[[ $(in_shell agent "ls -t") == $'one.txt\nold.txt' ]] || fail "ls -t: $(in_shell agent 'ls -t')"
[[ $(in_shell agent "cat -e one.txt") == 'needle$' ]] || fail "cat -e: $(in_shell agent 'cat -e one.txt')"
# shellcheck disable=SC2016  # the inner shell expands $1
[[ $(in_shell agent 'g() { grep -c "$1" one.txt; }; g needle') == 1 ]] || fail "a function named like an alias"
[[ $(in_shell agent "ls *.md one.txt 2>/dev/null; echo next") == $'one.txt\nnext' ]] || fail "a pattern without a match"
[[ $(in_shell agent "{ echo shown; echo hidden >&2; } 2>&1 >/dev/null | cat") == hidden ]] || fail "redirects before a pipe"

echo "agent shell: all checks passed"
