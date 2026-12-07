# set colours and size
set -g status-bg colour233
set -g status-fg colour238
set -g status-left-length 72
set -g status-right-length 144

# pane borders
set -g pane-border-style "fg=colour235"
set -g pane-active-border-style "fg=colour238"

# left and right status
set -g status on
set -g status-interval 5
set -g status-justify "centre"
# Clear the old hook's session-local override when reloading an existing session.
# On initial server startup there may not be a session yet.
if-shell -F '#{session_id}' 'set-option -u status-left'
# Git status belongs to the active pane, not to a session-wide shell hook.
set -g status-left "#[bg=colour236,fg=colour007] #H #[bg=colour234,fg=colour236]#[fg=colour245] #S #[default]#[bg=colour233,fg=colour234]#{?@workbench_vcs,,}#{@workbench_vcs}"
set -g status-right "#(~/.tmux/segments/combined)#[fg=colour213,bg=colour016] %H:%M"

# center window status
setw -g window-status-separator ""
setw -g window-status-format "#[bg=colour233,fg=colour238] #I #[fg=colour244]#W  #[default]"
setw -g window-status-current-format "#[bg=colour233,fg=colour008]#[bg=colour008,fg=colour255] #W #[bg=colour233,fg=colour008]#[default]"
