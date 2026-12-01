param(
    [switch]$db
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$composeFile = Join-Path $projectRoot "docker-compose.yml"
$databasePath = Join-Path $projectRoot "backend\agent\agent_db\agent.db"
$userConfigPath = Join-Path $env:USERPROFILE ".config\synapseForge"

if (-not (Test-Path -LiteralPath $userConfigPath -PathType Container)) {
    New-Item -ItemType Directory -Path $userConfigPath -Force | Out-Null
}

$env:SYNAPSEFORGE_USER_CONFIG_CONTEXT = $userConfigPath

$snapshotDirectory = $null
$snapshotPath = $null
$previousTarget = $env:SYNAPSEFORGE_BACKEND_TARGET
$previousDbContext = $env:SYNAPSEFORGE_AGENT_DB_CONTEXT

try {
    if ($db) {
        if (-not (Test-Path -LiteralPath $databasePath -PathType Leaf)) {
            throw "No se encontró backend\agent\agent_db\agent.db."
        }

        $snapshotDirectory = Join-Path $env:TEMP ("synapseforge-agent-db-" + [guid]::NewGuid().ToString("N"))
        New-Item -ItemType Directory -Path $snapshotDirectory | Out-Null
        $snapshotPath = Join-Path $snapshotDirectory "agent.db"
        $python = (Get-Command python -ErrorAction Stop).Source
        $snapshotScript = Join-Path $PSScriptRoot "snapshot_agent_db.py"
        & $python $snapshotScript $databasePath $snapshotPath
        if ($LASTEXITCODE -ne 0) {
            throw "No se pudo preparar una copia consistente de agent.db."
        }
        $env:SYNAPSEFORGE_BACKEND_TARGET = "backend-only-with-db"
        $env:SYNAPSEFORGE_AGENT_DB_CONTEXT = $snapshotDirectory
    }
    else {
        $env:SYNAPSEFORGE_BACKEND_TARGET = "backend-only"
        $env:SYNAPSEFORGE_AGENT_DB_CONTEXT = "."
    }

    Push-Location $projectRoot
    try {
        & docker compose -f $composeFile build backend
        if ($LASTEXITCODE -ne 0) {
            throw "Falló el build del backend."
        }

        & docker compose -f $composeFile up -d backend
        if ($LASTEXITCODE -ne 0) {
            throw "Falló el arranque del backend."
        }
    }
    finally {
        Pop-Location
    }
}
finally {
    if ($snapshotPath -and (Test-Path -LiteralPath $snapshotPath)) {
        Remove-Item -LiteralPath $snapshotPath -Force
    }
    if ($snapshotDirectory -and (Test-Path -LiteralPath $snapshotDirectory)) {
        Remove-Item -LiteralPath $snapshotDirectory -Force
    }

    if ($null -eq $previousTarget) {
        Remove-Item Env:\SYNAPSEFORGE_BACKEND_TARGET -ErrorAction SilentlyContinue
    }
    else {
        $env:SYNAPSEFORGE_BACKEND_TARGET = $previousTarget
    }
    if ($null -eq $previousDbContext) {
        Remove-Item Env:\SYNAPSEFORGE_AGENT_DB_CONTEXT -ErrorAction SilentlyContinue
    }
    else {
        $env:SYNAPSEFORGE_AGENT_DB_CONTEXT = $previousDbContext
    }
}
