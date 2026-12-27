#!/bin/bash
# AlphaNeuron — protected-files engine. Registry: PROTECTED_FILES.txt
#
#   ./tools/protect_files.sh list              show the registry grouped by class
#   ./tools/protect_files.sh check <path...>   classify paths. Exit 0 = safe to delete, 1 = protected, 2 = not in registry
#   ./tools/protect_files.sh verify            confirm every CRITICAL/IMPORTANT literal path still exists (exit 1 if not)
#   ./tools/protect_files.sh rm <path...>      guarded delete: refuses protected paths (and folders containing them);
#                                  DISPOSABLE paths are removed; unlisted paths ask for a typed confirmation
#
# Anyone (or any tool) about to delete something should run `./tools/protect_files.sh check <path>` first.
set -u

PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
REG="$PROJECT/PROTECTED_FILES.txt"
[ -f "$REG" ] || { echo "registry missing: $REG" >&2; exit 3; }

# Registry entries as "CLASS|pattern|reason" lines (comments/blank removed)
entries() { grep -vE '^\s*(#|$)' "$REG"; }

# Normalise a user path to project-relative, no leading ./ or trailing /
relpath() {
  local p="$1" abs
  case "$p" in /*) abs="$p" ;; *) abs="$PWD/$p" ;; esac
  abs="$(cd "$(dirname "$abs")" 2>/dev/null && printf '%s/%s' "$(pwd -P)" "$(basename "$abs")")" || abs="$abs"
  local root; root="$(cd "$PROJECT" && pwd -P)"
  case "$abs" in
    "$root") echo "." ;;
    "$root"/*) echo "${abs#"$root"/}" ;;
    *) echo "OUTSIDE" ;;
  esac
}

# Does relative path $1 fall under registry pattern $2 (path is the pattern, or inside it)?
under() {
  local rel="$1" pat="$2" base alt
  base="${pat%/}"
  alt=""; case "$base" in '**/'*) alt="${base#'**/'}" ;; esac
  # shellcheck disable=SC2053
  [[ "$rel" == $base || "$rel" == $base/* ]] && return 0
  # shellcheck disable=SC2053
  [ -n "$alt" ] && { [[ "$rel" == $alt || "$rel" == $alt/* ]] && return 0; }
  return 1
}

# Is a literal (non-glob) protected pattern inside directory $1? (deleting $1 would destroy it)
contains() {
  local rel="$1" pat="$2" base
  base="${pat%/}"
  case "$base" in *'*'*|*'?'*|*'['*) return 1 ;; esac
  [ "$rel" = "." ] && return 0
  [[ "$base" == "$rel"/* ]]
}

# classify <rel>  -> prints "CLASS|reason"   (precedence: CRITICAL > DISPOSABLE > IMPORTANT > UNLISTED)
classify() {
  local rel="$1" best="" reason="" cls pat why rank
  declare -i bestrank=0
  while IFS='|' read -r cls pat why; do
    cls="${cls// /}"; pat="${pat%"${pat##*[![:space:]]}"}"; pat="${pat#"${pat%%[![:space:]]*}"}"
    case "$cls" in CRITICAL) rank=4 ;; DISPOSABLE) rank=3 ;; IMPORTANT) rank=2 ;; *) continue ;; esac
    if under "$rel" "$pat"; then
      :
    elif { [ "$rank" -eq 4 ] || [ "$rank" -eq 2 ]; } && contains "$rel" "$pat"; then
      why="contains protected path: $pat"
    else
      continue
    fi
    if [ "$rank" -gt "$bestrank" ]; then bestrank=$rank; best=$cls; reason="$why"; fi
  done < <(entries)
  echo "${best:-UNLISTED}|${reason:-not in PROTECTED_FILES.txt}"
}

cmd_check() {
  [ $# -ge 1 ] || { echo "usage: tools/protect_files.sh check <path...>" >&2; exit 64; }
  local worst=0 p rel res cls why
  for p in "$@"; do
    rel="$(relpath "$p")"
    if [ "$rel" = OUTSIDE ]; then echo "OUTSIDE   $p (not in this project)"; [ $worst -lt 2 ] && worst=2; continue; fi
    res="$(classify "$rel")"; cls="${res%%|*}"; why="${res#*|}"
    printf '%-10s %s  — %s\n' "$cls" "$p" "$why"
    case "$cls" in
      CRITICAL|IMPORTANT) worst=1 ;;
      UNLISTED) [ $worst -lt 1 ] && worst=2 ;;
    esac
  done
  exit $worst
}

cmd_list() {
  local c
  for c in CRITICAL IMPORTANT DISPOSABLE; do
    echo "== $c =="
    entries | awk -F'|' -v c="$c" '$1==c {printf "  %-52s %s\n", $2, $3}'
  done
}

cmd_verify() {
  local missing=0 cls pat why
  while IFS='|' read -r cls pat why; do
    case "$cls" in CRITICAL|IMPORTANT) ;; *) continue ;; esac
    case "$pat" in *'*'*|*'?'*|*'['*) continue ;; esac   # wildcards can't be existence-checked
    case "$why" in *"(optional)"*) [ -e "$PROJECT/${pat%/}" ] || continue ;; esac  # may not exist yet
    if [ ! -e "$PROJECT/${pat%/}" ]; then echo "MISSING [$cls] $pat — $why"; missing=1; fi
  done < <(entries)
  [ $missing -eq 0 ] && echo "protect: all CRITICAL/IMPORTANT paths present"
  exit $missing
}

cmd_rm() {
  [ $# -ge 1 ] || { echo "usage: tools/protect_files.sh rm <path...>" >&2; exit 64; }
  local p rel res cls why ans
  # pass 1: refuse the whole request if anything is protected
  for p in "$@"; do
    rel="$(relpath "$p")"
    [ "$rel" = OUTSIDE ] && { echo "refused: $p is outside the project" >&2; exit 1; }
    [ -e "$p" ] || [ -L "$p" ] || { echo "no such path: $p" >&2; exit 1; }
    res="$(classify "$rel")"; cls="${res%%|*}"; why="${res#*|}"
    case "$cls" in
      CRITICAL|IMPORTANT) echo "REFUSED [$cls] $p — $why" >&2; echo "Edit PROTECTED_FILES.txt first if this is truly intended." >&2; exit 1 ;;
    esac
  done
  # pass 2: delete
  for p in "$@"; do
    rel="$(relpath "$p")"; res="$(classify "$rel")"; cls="${res%%|*}"
    if [ "$cls" = UNLISTED ]; then
      printf 'UNLISTED: %s is not in the registry. Type DELETE to remove it: ' "$p"
      read -r ans; [ "$ans" = DELETE ] || { echo "skipped $p"; continue; }
    fi
    rm -rf -- "$p" && echo "removed $p ($cls)"
  done
}

case "${1:-}" in
  list)   cmd_list ;;
  check)  shift; cmd_check "$@" ;;
  verify) cmd_verify ;;
  rm)     shift; cmd_rm "$@" ;;
  *) sed -n '2,11p' "$0"; exit 64 ;;
esac
