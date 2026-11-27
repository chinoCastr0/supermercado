# Levanta el entorno de desarrollo completo: PostgreSQL (Compose), FastAPI con
# recarga y Vite. Cada proceso queda en su propia ventana para ver sus logs y
# detenerlo con Ctrl+C. No aplica migraciones: el arranque nunca las aplica
# (ver docs/MIGRACIONES.md).
# 'Continue' a propósito: en PowerShell 5.1, con 'Stop', redirigir el stderr de
# docker lo convierte en error terminante. Los fallos se detectan por código de
# salida y se lanzan con throw.
$ErrorActionPreference = 'Continue'
# Si algo falla, la ventana queda abierta para leer el motivo.
trap { Write-Host "`nERROR: $_" -ForegroundColor Red; Read-Host 'Enter para cerrar'; exit 1 }
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Test-Port([int]$port) {
    $client = New-Object Net.Sockets.TcpClient
    try { $client.Connect('127.0.0.1', $port); return $true } catch { return $false } finally { $client.Dispose() }
}

function Wait-Until([scriptblock]$condition, [int]$seconds, [string]$what) {
    Write-Host "Esperando $what..." -NoNewline
    for ($i = 0; $i -lt $seconds; $i++) {
        if (& $condition) { Write-Host ' listo.'; return $true }
        Start-Sleep -Seconds 1; Write-Host '.' -NoNewline
    }
    Write-Host ' tiempo agotado.'
    return $false
}

# Docker Desktop: arrancarlo si el motor no responde.
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    $dockerExe = @(
        "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe",
        "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $dockerExe) { throw 'No se encontró Docker Desktop.' }
    Start-Process $dockerExe
    if (-not (Wait-Until { docker info *> $null; $LASTEXITCODE -eq 0 } 120 'a Docker')) {
        throw 'Docker no respondió a tiempo.'
    }
}

# Se arranca el contenedor local existente en vez de `docker compose up`: el
# compose actual es el de producción (no publica PostgreSQL y exige variables
# del backend), y recrearlo quitaría la publicación 127.0.0.1:5433 que usa
# backend\.env. Los datos viven en el volumen, no en el contenedor.
$dbContainer = 'supermercado-database-1'
docker container inspect $dbContainer *> $null
if ($LASTEXITCODE -ne 0) {
    throw "No existe el contenedor $dbContainer. Crear una base local publicada en loopback (ver README, Levantar PostgreSQL)."
}
docker start $dbContainer | Out-Null
if ($LASTEXITCODE -ne 0) { throw "No se pudo iniciar $dbContainer." }

# El backend local usa el puerto de DATABASE_URL en backend\.env.
$dbPort = 5432
$dbLine = Get-Content backend\.env | Where-Object { $_ -match '^DATABASE_URL=.*:(\d+)/' } | Select-Object -First 1
if ($dbLine -match ':(\d+)/') { $dbPort = [int]$Matches[1] }
if (-not (Wait-Until { Test-Port $dbPort } 60 "a PostgreSQL en el puerto $dbPort")) {
    Write-Warning "Nada escucha en 127.0.0.1:$dbPort. Compose no publica el puerto de PostgreSQL; ver README (Levantar PostgreSQL)."
}

if (-not (Test-Port 8000)) {
    Start-Process powershell -WorkingDirectory "$root\backend" -ArgumentList '-NoExit', '-Command',
        "`$Host.UI.RawUI.WindowTitle='Backend :8000'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"
}
if (-not (Test-Port 5173)) {
    Start-Process powershell -WorkingDirectory $root -ArgumentList '-NoExit', '-Command',
        "`$Host.UI.RawUI.WindowTitle='Frontend :5173'; npm run dev"
}

if (Wait-Until { Test-Port 5173 } 60 'a Vite') { Start-Process 'http://localhost:5173' }
Start-Sleep -Seconds 3
