# Sourced from ~/.bashrc. When cd fails, ask yanantin where that name lives (2026-12-16).
# A tool you must remember sits at the bottom of the chest; this one answers at the failure.
# Silent when the index has nothing, slow (>3 s), or unreachable. cd's own exit status is kept.
cd() {
  builtin cd "$@"
  local rc=$?
  if [ $rc -ne 0 ] && [ $# -gt 0 ]; then
    local target="${!#}"
    case "$target" in -*) return $rc ;; esac
    target="${target%/}"
    timeout 3 "$HOME/projects/yanantin/.venv/bin/yanantin-find" --where "${target##*/}" >&2 2>/dev/null
  fi
  return $rc
}
