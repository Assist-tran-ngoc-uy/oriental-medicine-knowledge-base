[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$OutputDirectory,
    [switch]$SkipStopWorkers,
    [switch]$SkipQdrant,
    [string]$QdrantUrl = "http://127.0.0.1:6333"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

function Get-EnvValue([string]$Name, [string]$Default) {
    if (Test-Path ".env") {
        $line = Get-Content ".env" | Where-Object { $_ -match "^\s*$Name\s*=" } | Select-Object -Last 1
        if ($line) { return ($line -split "=", 2)[1].Trim().Trim('"') }
    }
    return $Default
}

function Invoke-Compose([string[]]$Arguments) {
    & docker compose @Arguments
    if ($LASTEXITCODE -ne 0) { throw "docker compose $($Arguments -join ' ') thất bại ($LASTEXITCODE)" }
}

$Collection = Get-EnvValue "QDRANT_COLLECTION" "medical_knowledge_v1"
$Workers = @("worker-core", "worker-ocr", "worker-embedding")
$Target = New-Item -ItemType Directory -Force -Path $OutputDirectory
$StorageTarget = Join-Path $Target.FullName "storage"
$StoppedWorkers = @()

try {
    if (-not $SkipStopWorkers) {
        $running = @(& docker compose ps --services --status running)
        $StoppedWorkers = @($Workers | Where-Object { $running -contains $_ })
        if ($StoppedWorkers.Count -gt 0) {
            Write-Host "Tạm dừng worker: $($StoppedWorkers -join ', ')"
            Invoke-Compose (@("stop") + $StoppedWorkers)
        }
    }

    Write-Host "Dump PostgreSQL..."
    Invoke-Compose @("exec", "-T", "postgres", "pg_dump", "-U", "oriental", "-d", "oriental", "-Fc", "-f", "/tmp/oriental.dump")
    Invoke-Compose @("cp", "postgres:/tmp/oriental.dump", (Join-Path $Target.FullName "postgres.dump"))
    Invoke-Compose @("exec", "-T", "postgres", "rm", "-f", "/tmp/oriental.dump")

    Write-Host "Sao chép storage (originals, pages, crops)..."
    foreach ($folder in @("originals", "pages", "crops")) {
        $source = Join-Path "storage" $folder
        $destination = Join-Path $StorageTarget $folder
        New-Item -ItemType Directory -Force -Path $destination | Out-Null
        if (Test-Path $source) {
            Get-ChildItem -Path $source -Force | Where-Object { $_.Name -ne ".gitkeep" } |
                Copy-Item -Destination $destination -Recurse -Force
        }
    }

    if (-not $SkipQdrant) {
        Write-Host "Tạo snapshot Qdrant cho collection $Collection..."
        try {
            $snapshot = Invoke-RestMethod -Method Post -Uri "$QdrantUrl/collections/$Collection/snapshots?wait=true"
            $name = $snapshot.result.name
            Invoke-WebRequest -UseBasicParsing -Uri "$QdrantUrl/collections/$Collection/snapshots/$name" `
                -OutFile (Join-Path $Target.FullName "qdrant-$Collection.snapshot")
            Invoke-RestMethod -Method Delete -Uri "$QdrantUrl/collections/$Collection/snapshots/$name" | Out-Null
        }
        catch {
            Write-Warning "Không tạo được snapshot Qdrant ($($_.Exception.Message)). Sau restore có thể dựng lại bằng POST /api/v1/books/{id}/reindex."
        }
    }

    Write-Host "Ghi manifest checksum..."
    $root = $Target.FullName.TrimEnd('\') + '\'
    $files = Get-ChildItem -Path $Target.FullName -Recurse -File | Where-Object { $_.Name -ne "manifest.json" } |
        ForEach-Object {
            [ordered]@{
                path   = $_.FullName.Substring($root.Length).Replace('\', '/')
                size   = $_.Length
                sha256 = (Get-FileHash -Algorithm SHA256 -Path $_.FullName).Hash.ToLowerInvariant()
            }
        }
    [ordered]@{
        created_at        = (Get-Date).ToUniversalTime().ToString("o")
        qdrant_collection = $Collection
        files             = @($files)
    } | ConvertTo-Json -Depth 5 | Out-File -Encoding utf8 (Join-Path $Target.FullName "manifest.json")

    Write-Host "Backup hoàn tất: $($Target.FullName)"
}
finally {
    if ($StoppedWorkers.Count -gt 0) {
        Write-Host "Khởi động lại worker: $($StoppedWorkers -join ', ')"
        & docker compose start @StoppedWorkers
    }
}
