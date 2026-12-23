#!/usr/bin/env bash
# Install macOS-specific packages, casks, and utilities
# Only runs on macOS - skipped on Linux

# Get the directory where this script is located
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Go up to dotfiles root and then to util/
DOTFILES_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"

# shellcheck disable=SC1091
source "$DOTFILES_ROOT/util/common.sh"
# shellcheck disable=SC1091
source "$DOTFILES_ROOT/util/detect_os.sh"

# Exit early if not on macOS
if [ "$OS_TYPE" != "macos" ]; then
	echo "⏩ Skipping macOS-specific packages (not on macOS)"
	exit 0
fi

dry_run=0

# Extract parameters
while test $# -gt 0
do
	case "$1" in
		--dry-run) dry_run=1
			;;
	esac
	shift
done

echo "Installing macOS-specific packages and applications..."

# Add Homebrew taps
pkg_add_tap "bramstein/webfonttools" ${dry_run}

# Font tools
pkg_install "sfnt2woff" ${dry_run}
pkg_install "sfnt2woff-zopfli" ${dry_run}
pkg_install "woff2" ${dry_run}

# macOS-specific utilities
pkg_install "cliclick" ${dry_run}

# Notifications that run a command on a click (the notify devbridge handler: a click on an agent's
# ping runs agent-jump-click). macOS refuses it until it's opened once as an app and allowed:
# open "$(brew --prefix terminal-notifier)/terminal-notifier.app" --args -message test
pkg_install "terminal-notifier" ${dry_run}

# uv: runs the uv-script tools (agent-tower, agent-sessions-tui)
pkg_install "uv" ${dry_run}

# Window management (AeroSpace)
pkg_add_tap "nikitabobko/tap" ${dry_run}
pkg_install_cask "nikitabobko/tap/aerospace" ${dry_run}

# Window borders (JankyBorders — started by AeroSpace's after-startup-command)
pkg_add_tap "FelixKratz/formulae" ${dry_run}
pkg_install "borders" ${dry_run}

# Eternal Terminal: a supported build (7.0.0+1) is preinstalled at /usr/local/bin/et.
# Do NOT install from the MisterTea tap — it is pinned at 6.2.11 and
# shadows that build on PATH, which breaks the ssh wrappers that use it.

# Network tools (macOS only)
pkg_install "nmap" ${dry_run}
pkg_install "socat" ${dry_run}

# Docker (macOS only)
pkg_install "docker" ${dry_run}

# Quick Look plugin
pkg_install_cask "qlstephen" ${dry_run}

# GUI Applications
pkg_install_cask "alfred@5" ${dry_run}  # the licence is for v5: the alfred cask is v6 now
pkg_install_cask "firefox" ${dry_run}
pkg_install_cask "firefox@developer-edition" ${dry_run}
pkg_install_cask "ghostty" ${dry_run}
pkg_install_cask "visual-studio-code" ${dry_run}
pkg_install_cask "jetbrains-toolbox" ${dry_run}
pkg_install_cask "bartender" ${dry_run}
pkg_install_cask "obsidian" ${dry_run}

# Fonts (Nerd Fonts for terminal icons)
pkg_install_cask "font-meslo-lg-nerd-font" ${dry_run}
pkg_install_cask "font-jetbrains-mono-nerd-font" ${dry_run}

echo "✅ macOS-specific packages installation complete!"
