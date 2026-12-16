# TinyCUA installer for Windows (Docker Desktop).
#
# TinyCUA needs Linux, so on Windows it runs in Docker. Downloads the TinyCUA source, writes .env from .env.example and starts the
# Docker container. Run it again to update; .env and your data are kept.
#
#   irm https://raw.githubusercontent.com/VJyzCELERY/TINYCUA/main/install.ps1 | iex
#
# Environment:
#   TINYCUA_HOME  Install folder (default: ~\tinycua).
#   TINYCUA_REF   Branch, tag or commit to install (default: main).

$ErrorActionPreference = 'Stop'

$repo = 'VJyzCELERY/TINYCUA'
$ref = if ($env:TINYCUA_REF) { $env:TINYCUA_REF } else { 'main' }
$dir = if ($env:TINYCUA_HOME) { $env:TINYCUA_HOME } else { Join-Path $HOME 'tinycua' }

# Run a command line quietly and return whether it succeeded.
function Test-Command([string]$Line) {
    cmd /c "$Line >nul 2>&1"
    return $LASTEXITCODE -eq 0
}

# Return the last value of a key in .env, or $null.
function Get-Setting([string]$Key) {
    $lines = @(Get-Content .env | Where-Object { $_ -match "^$Key=" })
    if ($lines.Count -eq 0) { return $null }
    return $lines[-1].Substring($Key.Length + 1)
}

foreach ($tool in 'docker', 'tar') {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        throw "$tool is required but was not found"
    }
}
if (-not (Test-Command 'docker compose version')) { throw 'Docker Compose v2 is required (docker compose)' }
if (-not (Test-Command 'docker info')) { throw 'Docker is not running. Start Docker Desktop and try again.' }

New-Item -ItemType Directory -Force -Path $dir | Out-Null
Set-Location $dir
$dir = (Get-Location).Path

Write-Host "Downloading TinyCUA ($ref) into $dir"
$archive = Join-Path ([IO.Path]::GetTempPath()) "tinycua-$PID.tar.gz"
try {
    Invoke-WebRequest -UseBasicParsing "https://github.com/$repo/archive/$ref.tar.gz" -OutFile $archive
    tar -xzf $archive --strip-components=1
    if ($LASTEXITCODE -ne 0) { throw 'could not unpack the download' }
}
finally {
    Remove-Item -Force -ErrorAction SilentlyContinue $archive
}

if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
    # Windows folders cannot hold the sandbox data, so the Docker volume is used.
    # The workspace is written as a full path because compose has no $PWD here,
    # and it is mounted at /workspace because a Windows path cannot be one in
    # the container.
    $extra = "`n# Set by install.ps1.`nTINYCUA_DATA=tinycua-data`nTINYCUA_WORKSPACE=$(Join-Path $dir 'workspace')`nTINYCUA_WORKSPACE_TARGET=/workspace`n"
    [IO.File]::AppendAllText((Join-Path $dir '.env'), $extra)
}

$workspace = Get-Setting 'TINYCUA_WORKSPACE'
if (-not $workspace) { $workspace = 'workspace' }
New-Item -ItemType Directory -Force -Path $workspace | Out-Null

docker compose up --build -d
if ($LASTEXITCODE -ne 0) { throw 'docker compose failed' }

$port = Get-Setting 'TINYCUA_PORT'
if (-not $port) { $port = '48765' }
Write-Host "TinyCUA is running at http://127.0.0.1:$port"
Write-Host "Use a workdir under /workspace, which is $workspace on this computer."
Write-Host "Stop it with: cd `"$dir`"; docker compose down"
