#!/usr/bin/env zsh
# Run from the Git directory to measure, without changing the checkout:
# zsh -f /path/to/workbench/tests/benchmark_git_prompt.zsh [iterations] [vcs_file]
emulate -L zsh
unset TMUX TMUX_PANE
zmodload zsh/datetime
zmodload zsh/zselect
local source_file=${2:-${0:A:h:h}/zsh/vcs_info}
local -i iterations=${1:-10}
(( iterations > 0 )) || exit 1
source "$source_file"
COLUMNS=160
margin-set
print 'iteration,foreground_ms,result_ms'
for (( i=1; i<=iterations; i++ )); do
  if (( ${+functions[_vcs_collect]} )); then
    _vcs_invalidate
  fi
  local start=$EPOCHREALTIME
  update-vcs-info
  local foreground=$(( (EPOCHREALTIME - start) * 1000 ))
  while [[ -n ${_vcs_fd-} ]]; do
    if (( EPOCHREALTIME - start > 10 )); then
      _vcs_stop
      print -u2 -- 'Git prompt worker timed out'
      exit 1
    fi
    zselect -t 10 -r "$_vcs_fd"
    _vcs_ready "$_vcs_fd"
  done
  printf '%d,%.3f,%.3f\n' "$i" "$foreground" "$(( (EPOCHREALTIME - start) * 1000 ))"
done
