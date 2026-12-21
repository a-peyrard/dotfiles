# some global env vars
export DEFAULT_USER=augustin
export EDITOR="vim"
# Fall back only when $TERM has no terminfo (keeps tmux-256color inside tmux). zsh/terminfo
# answers without forking infocmp, which ran twice per tmux pane (its `zsh -c` reads this file too)
zmodload zsh/terminfo; [[ -n ${terminfo[cols]} ]] || export TERM=xterm-256color
