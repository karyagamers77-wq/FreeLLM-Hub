#!/data/data/com.termux/files/usr/bin/bash
# Termux: install the agents that have a working package.
set -e
pkg install -y tur-repo
pkg update -y
pkg install -y opencode git
opencode --version
echo "OpenCode installed. Restart the Hub."
