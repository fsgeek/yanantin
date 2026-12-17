# Sourced from ~/.bashrc. When cd fails, ask yanantin where that name lives (2026-12-16).
# A tool you must remember sits at the bottom of the chest; this one answers at the failure.
# Silent when the index has nothing, slow (>3 s; killed at 4 s), or unreachable. cd's own exit
# status is kept. Codex review 2026-12-16: readonly rc, cd a//, cd a b, hung lookup.
cd() {
  builtin cd "$@"
  local __yanantin_cd_rc=$?
  if [ $__yanantin_cd_rc -ne 0 ]; then
    local arg target="" n=0
    for arg in "$@"; do
      case "$arg" in --|-L|-P|-e|-@) ;; *) target=$arg; n=$((n + 1)) ;; esac
    done
    if [ $n -eq 1 ] && [ "$target" != "-" ]; then
      while [ "${target%/}" != "$target" ]; do target=${target%/}; done
      target=${target##*/}
      [ -n "$target" ] && timeout -k 1 3 "$HOME/projects/yanantin/.venv/bin/yanantin-find" \
        "--where=$target" >&2 2>/dev/null </dev/null
    fi
  fi
  return $__yanantin_cd_rc
}
