# One-step install: powershell -c "irm https://raw.githubusercontent.com/karyagamers77-wq/FreeLLM-Hub/main/install.ps1 | iex"
$ErrorActionPreference = "Stop"

function Need($cmd, $id) {
    if (Get-Command $cmd -ErrorAction SilentlyContinue) { return }
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "Pasang dulu $cmd (git-scm.com, python.org, nodejs.org), lalu jalankan lagi."
    }
    winget install -e --id $id --accept-source-agreements --accept-package-agreements
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what gagal" } }

Need git Git.Git
Need python Python.Python.3.12
Need npm OpenJS.NodeJS.LTS

$dir = $env:FREELLM_DIR
if (-not $dir) {
    $dir = Join-Path $HOME "FreeLLM-Hub"
    if (Test-Path "$dir\.git") { git -C $dir pull --ff-only } else { git clone https://github.com/karyagamers77-wq/FreeLLM-Hub $dir }
    Check "git"
}
cmd /c "`"$dir\install.bat`""; Check "install.bat"
npm install -g opencode-ai; Check "npm"

$bin = Join-Path $HOME ".freellm\bin"
New-Item -ItemType Directory -Force $bin | Out-Null
Set-Content "$bin\freellm.cmd" "@`"$dir\.venv\Scripts\python.exe`" `"$dir\freellm.py`" %*" -Encoding Default
$user = [Environment]::GetEnvironmentVariable("Path", "User")
if ($user -notlike "*$bin*") { [Environment]::SetEnvironmentVariable("Path", "$user;$bin", "User") }
$env:Path += ";$bin"
Write-Host "`nSelesai. Buka terminal baru, ketik:  freellm keys  lalu  freellm"
