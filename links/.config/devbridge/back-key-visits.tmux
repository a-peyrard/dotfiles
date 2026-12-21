# The cross-tab back key's visits (12-12, a try): where he goes, one line per visit to
# ~/.cache/agent-sessions/visits.log, "<epoch.ms> fin|swc <session> <pane>": fin, a client's focus-in
# (its Ghostty tab came forward: tmux's focus-events); swc, a session's current window changed
# (the jump handler's key counts it only in the tab in front: tools select windows in background
# sessions). One perl in the background per event, no $ nor backslash (tmux expands both when it
# parses the hook). Sourced on each host by the try (TRY.md); kept: into .tmux.conf.
set-hook -g 'client-focus-in[30]' "run-shell -b \"perl -MTime::HiRes=time -e 'open F, q(>>), glob q(~/.cache/agent-sessions/visits.log) and printf F qq(%.3f %s).chr(10), time, qq(@ARGV)' fin #{q:session_name} #{pane_id}\""
set-hook -g 'session-window-changed[30]' "run-shell -b \"perl -MTime::HiRes=time -e 'open F, q(>>), glob q(~/.cache/agent-sessions/visits.log) and printf F qq(%.3f %s).chr(10), time, qq(@ARGV)' swc #{q:session_name} #{pane_id}\""
