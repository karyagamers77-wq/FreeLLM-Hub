#!/data/data/com.termux/files/usr/bin/bash
# Install FreeLLM-Hub on Android (Termux).
set -e
cd "$(dirname "$0")"
pkg update -y
DEBIAN_FRONTEND=noninteractive apt-get upgrade -y -o Dpkg::Options::=--force-confnew
pkg install -y python python-psutil nodejs rust binutils
# pydantic-core is compiled from source and needs the Android API level
export ANDROID_API_LEVEL="$(getprop ro.build.version.sdk 2>/dev/null || true)"
export ANDROID_API_LEVEL="${ANDROID_API_LEVEL:-24}"
python -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt
(cd dashboard && npm ci --no-fund --no-audit && npm run build)
if [ ! -f .env ]; then
  cp .env.example .env
  echo "HUB_MIN_FREE_MB=512" >> .env
  echo "HUB_CRITICAL_FREE_MB=256" >> .env
fi
echo "Installed. Start with: .venv/bin/python -m hub"
