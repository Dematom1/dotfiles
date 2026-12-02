#!/usr/bin/env bash
# Gate the managed `av` command on Firstmate's registered project identity.
# This only gates CLI availability. It never changes `av` arguments or policy.
set -euo pipefail

AV_VENDOR_CLI=${AV_VENDOR_CLI:-/usr/local/bin/av}

# Git environment overrides can redirect repository discovery and config reads.
git() {
  /usr/bin/env -i PATH=/usr/bin:/bin HOME="$HOME" /usr/bin/git "$@"
}

fail() {
  printf 'av unavailable: %s\n' "$1" >&2
  exit 126
}

absolute_dir() {
  local path=$1
  [ -d "$path" ] || return 1
  CDPATH='' cd -P -- "$path" && pwd -P
}

# A trusted path may not contain a symlink at any component. Firstmate and Git
# provide the identity binding; this check prevents a second spelling of it.
contains_symlink() {
  local path=$1 rest component current=/
  case "$path" in
    /*) rest=${path#/} ;;
    *) return 1 ;;
  esac
  while [ -n "$rest" ]; do
    case "$rest" in
      */*) component=${rest%%/*}; rest=${rest#*/} ;;
      *) component=$rest; rest= ;;
    esac
    [ -n "$component" ] || continue
    current="$current$component"
    [ ! -L "$current" ] || return 0
    current="$current/"
  done
  return 1
}

same_path() {
  [ "$1" = "$2" ]
}

field() {
  local key=$1 line value count=0
  while IFS= read -r line; do
    case "$line" in
      "$key"=*)
        count=$((count + 1))
        value=${line#*=}
        ;;
    esac
  done < "$META"
  [ "$count" -eq 1 ] || return 1
  printf '%s\n' "$value"
}

project_identity() {
  local candidate=$1 candidate_root candidate_common
  [ -d "$candidate" ] || return 1
  [ ! -L "$candidate" ] || return 1
  contains_symlink "$candidate" && return 1
  candidate_root=$(absolute_dir "$candidate") || return 1
  same_path "$candidate_root" "$candidate" || return 1
  [ -d "$candidate/.git" ] || return 1
  [ ! -L "$candidate/.git" ] || return 1
  git_root=$(git -C "$candidate" rev-parse --path-format=absolute --show-toplevel 2>/dev/null) || return 1
  same_path "$git_root" "$candidate" || return 1
  candidate_common=$(git -C "$candidate" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || return 1
  same_path "$candidate_common" "$candidate/.git" || return 1
  REGISTERED_COMMON=$candidate_common
}

registered_project() {
  local candidate=$1 name
  while IFS= read -r name; do
    [ -n "$name" ] || continue
    case "$name" in
      *[!A-Za-z0-9._-]*) continue ;;
    esac
    candidate="$PROJECTS/$name"
    project_identity "$candidate" || continue
    if same_path "$candidate" "$1"; then
      return 0
    fi
  done < <(awk '
    /^[[:space:]]*-[[:space:]]+[A-Za-z0-9._-]+([[:space:]]+\[[^]]*\])?[[:space:]]+-/ { print $2 }
  ' "$REGISTRY")
  return 1
}

canonical_project() {
  local candidate=$1 home_root canonical_root
  home_root=$(absolute_dir "$HOME") || return 1
  same_path "$home_root" "$HOME" || return 1
  canonical_root="$HOME/Code/dotfiles"
  same_path "$candidate" "$canonical_root" || return 1
  project_identity "$candidate" || return 1
  registered_project "$PROJECTS/dotfiles"
}

canonical_infrastructure_project() {
  local candidate=$1 home_root canonical_root origin
  home_root=$(absolute_dir "$HOME") || return 1
  same_path "$home_root" "$HOME" || return 1
  canonical_root="$HOME/Code/infrastructure"
  same_path "$candidate" "$canonical_root" || return 1
  project_identity "$candidate" || return 1
  origin=$(git -C "$candidate" config --get-all remote.origin.url 2>/dev/null) || return 1
  case "$origin" in
    git@github.com:dematom-labs/infrastructure.git|https://github.com/dematom-labs/infrastructure.git) ;;
    *) return 1 ;;
  esac
}

# An Infinitary task copy of a clone owned by dematom-labs or Dematom1 on GitHub.
# Infinitary writes branch.<name>.infinitaryTask=<task id> into the clone's own
# Git settings when it makes the copy. No environment variable is consulted, and
# the copy's current branch is ignored because pull request takeovers use the
# pull request's branch.
infinitary_task_copy() {
  local root=$1 home_root worktrees parent id common clone origin lowered
  local listed=0 record key mark branch
  home_root=$(absolute_dir "$HOME") || return 1
  same_path "$home_root" "$HOME" || return 1
  worktrees="$HOME/Library/Application Support/infinitary/worktrees"
  contains_symlink "$worktrees" && return 1
  parent=${root%/*}
  id=${root##*/}
  same_path "$parent" "$worktrees" || return 1
  case "$id" in
    [0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]) ;;
    *) return 1 ;;
  esac
  [ -f "$root/.git" ] || return 1
  [ ! -L "$root/.git" ] || return 1
  common=$(git -C "$root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || return 1
  common=$(absolute_dir "$common") || return 1
  case "$common" in */.git) clone=${common%/.git} ;; *) return 1 ;; esac
  project_identity "$clone" || return 1
  origin=$(git -C "$clone" config --local --no-includes --get-all remote.origin.url 2>/dev/null) || return 1
  case "$origin" in ''|*$'\n'*) return 1 ;; esac
  lowered=$(printf '%s' "$origin" | tr 'A-Z' 'a-z')
  case "$lowered" in
    git@github.com:dematom-labs/*|https://github.com/dematom-labs/*) ;;
    git@github.com:dematom1/*|https://github.com/dematom1/*) ;;
    *) return 1 ;;
  esac
  case "${lowered#*github.com?}" in */*/*|*[!a-z0-9./_-]*) return 1 ;; esac
  while IFS= read -r -d '' record; do
    [ "$record" = "worktree $root" ] && listed=1
  done < <(git -C "$clone" worktree list --porcelain -z 2>/dev/null)
  [ "$listed" -eq 1 ] || return 1
  while IFS= read -r -d '' record; do
    key=${record%%$'\n'*}
    mark=${record#*$'\n'}
    [ "$mark" = "$id" ] || continue
    branch=${key#branch.}
    branch=${branch%.infinitarytask}
    git -C "$clone" show-ref --verify --quiet "refs/heads/$branch" && return 0
  done < <(git -C "$clone" config --local --no-includes --null --get-regexp '^branch\..*\.infinitarytask$' 2>/dev/null)
  return 1
}

[ -x "$AV_VENDOR_CLI" ] || fail "the signed vendor CLI is not executable"
PWD_PHYSICAL=$(pwd -P) || fail "working directory cannot be resolved"
contains_symlink "$PWD_PHYSICAL" && fail "working directory contains a symlink"

CURRENT_ROOT=$(git -C "$PWD_PHYSICAL" rev-parse --path-format=absolute --show-toplevel 2>/dev/null) ||
  fail "working directory is not a Git worktree"
CURRENT_ROOT=$(absolute_dir "$CURRENT_ROOT") || fail "Git worktree root cannot be resolved"

if infinitary_task_copy "$CURRENT_ROOT"; then
  exec "$AV_VENDOR_CLI" "$@"
fi

FM_HOME=${FM_HOME:-${HOME:?}/agent-workspace}
[ "${FM_HOME#/}" != "$FM_HOME" ] || fail "Firstmate home must be absolute"
[ ! -L "$FM_HOME" ] || fail "Firstmate home is a symlink"
contains_symlink "$FM_HOME" && fail "Firstmate home contains a symlink"
FM_HOME=$(absolute_dir "$FM_HOME") || fail "Firstmate home is not a directory"

DATA="$FM_HOME/data"
PROJECTS="$FM_HOME/projects"
STATE="$FM_HOME/state"
REGISTRY="$DATA/projects.md"
if ! [ -d "$DATA" ] || ! [ -d "$PROJECTS" ] || ! [ -d "$STATE" ]; then
  fail "Firstmate home is incomplete"
fi
for path in "$DATA" "$PROJECTS" "$STATE" "$REGISTRY"; do
  [ ! -L "$path" ] || fail "Firstmate identity path is a symlink"
done
[ -f "$REGISTRY" ] || fail "Firstmate project registry is missing"

# Task-free availability rules: README.md, "Firstmate project availability".
if registered_project "$CURRENT_ROOT" || canonical_project "$CURRENT_ROOT"; then
  exec "$AV_VENDOR_CLI" "$@"
fi

if [ -z "${FM_TASK_ID:-}" ] && canonical_infrastructure_project "$CURRENT_ROOT"; then
  exec "$AV_VENDOR_CLI" "$@"
fi

TASK_ID=${FM_TASK_ID:-}
case "$TASK_ID" in
  ''|*[!A-Za-z0-9._-]*) fail "isolated copy has no valid Firstmate task identity" ;;
esac
META="$STATE/$TASK_ID.meta"
[ -f "$META" ] || fail "Firstmate task identity is missing"
[ ! -L "$META" ] || fail "Firstmate task metadata is a symlink"
contains_symlink "$META" && fail "Firstmate task metadata contains a symlink"

PROJECT_META_INPUT=$(field project) || fail "Firstmate task metadata has no unique project binding"
WORKTREE_META_INPUT=$(field worktree) || fail "Firstmate task metadata has no unique worktree binding"
KIND_META=$(field kind) || fail "Firstmate task metadata has no unique task kind"
case "$KIND_META" in ship|scout) ;; *) fail "task is not an isolated Firstmate worker" ;; esac
case "$PROJECT_META_INPUT:$WORKTREE_META_INPUT" in
  /*:/*) ;;
  *) fail "Firstmate task paths must be absolute" ;;
esac
if [ -L "$PROJECT_META_INPUT" ] || [ -L "$WORKTREE_META_INPUT" ]; then
  fail "Firstmate task path is a symlink"
fi
contains_symlink "$PROJECT_META_INPUT" && fail "Firstmate project path contains a symlink"
contains_symlink "$WORKTREE_META_INPUT" && fail "Firstmate worktree path contains a symlink"
PROJECT_META=$(absolute_dir "$PROJECT_META_INPUT") || fail "Firstmate project binding is not a directory"
WORKTREE_META=$(absolute_dir "$WORKTREE_META_INPUT") || fail "Firstmate worktree binding is not a directory"
same_path "$PROJECT_META_INPUT" "$PROJECT_META" || fail "Firstmate project path is not physical"
same_path "$WORKTREE_META_INPUT" "$WORKTREE_META" || fail "Firstmate worktree path is not physical"

registered_project "$PROJECT_META" || fail "task project is not a registered canonical clone"
same_path "$CURRENT_ROOT" "$WORKTREE_META" || fail "working directory is not the bound isolated copy"
[ -f "$WORKTREE_META/.git" ] || fail "bound path is not a linked Git worktree"
[ ! -L "$WORKTREE_META/.git" ] || fail "bound Git metadata is a symlink"

WORKTREE_COMMON=$(git -C "$WORKTREE_META" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) ||
  fail "isolated copy has no Git identity"
same_path "$WORKTREE_COMMON" "$REGISTERED_COMMON" ||
  fail "isolated copy is not cryptographically bound to the registered clone"

listed=0
while IFS= read -r line; do
  case "$line" in
    "worktree "*)
      listed_path=${line#worktree }
      [ "$listed_path" = "$WORKTREE_META" ] && listed=1
      ;;
  esac
done < <(git -C "$PROJECT_META" worktree list --porcelain 2>/dev/null)
[ "$listed" -eq 1 ] || fail "isolated copy is not registered by Git"

exec "$AV_VENDOR_CLI" "$@"
