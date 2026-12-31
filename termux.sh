#!/data/data/com.termux/files/usr/bin/bash
# Install FreeLLM-Hub on Android (Termux).
set -e
cd "$(dirname "$0")"
pkg update -y
DEBIAN_FRONTEND=noninteractive apt-get upgrade -y -o Dpkg::Options::=--force-confnew
pkg install -y python python-psutil nodejs rust binutils
# A rustup without a toolchain (e.g. in ~/.cargo/bin) must not shadow Termux's rustc
export PATH="$PREFIX/bin:$PATH"
rustc --version || { echo "rustc does not run. Try: pkg uninstall rustup; pkg reinstall rust"; exit 1; }
# pydantic-core is compiled from source and needs the Android API level
export ANDROID_API_LEVEL="$(getprop ro.build.version.sdk 2>/dev/null || true)"
export ANDROID_API_LEVEL="${ANDROID_API_LEVEL:-24}"
python -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt
(cd dashboard && npm ci --no-fund --no-audit && node node_modules/vite/bin/vite.js build)
if [ ! -f .env ]; then
  cp .env.example .env
  echo "HUB_MIN_FREE_MB=512" >> .env
  echo "HUB_CRITICAL_FREE_MB=256" >> .env
fi
printf '#!%s/bin/sh\nexec "%s/.venv/bin/python" "%s/freellm.py" "$@"\n' "$PREFIX" "$PWD" "$PWD" > "$PREFIX/bin/freellm"
chmod +x "$PREFIX/bin/freellm"
echo "Installed. Chat: bash install-agents.sh, then: freellm keys, then: freellm"
