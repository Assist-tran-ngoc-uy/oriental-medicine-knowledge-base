[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$BackupDirectory,
    [switch]$SkipQdrant,
    [switch]$Force,
    [string]$QdrantUrl = "http://127.0.0.1:6333"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

function Invoke-Compose([string[]]$Arguments) {
    & docker compose @Arguments
    if ($LASTEXITCODE -ne 0) { throw "docker compose $($Arguments -join ' ') thất bại ($LASTEXITCODE)" }
}

$Source = (Resolve-Path $BackupDirectory).Path
$ManifestPath = Join-Path $Source "manifest.json"
if (-not (Test-Path $ManifestPath)) { throw "Thiếu manifest.json trong $Source" }
$Manifest = Get-Content -Raw -Encoding utf8 $ManifestPath | ConvertFrom-Json

Write-Host "Kiểm checksum $($Manifest.files.Count) tệp..."
foreach ($file in $Manifest.files) {
    $path = Join-Path $Source ($file.path -replace '/', '\')
    if (-not (Test-Path $path)) { throw "Thiếu tệp trong backup: $($file.path)" }
    $hash = (Get-FileHash -Algorithm SHA256 -Path $path).Hash.ToLowerInvariant()
    if ($hash -ne $file.sha256) { throw "Sai checksum: $($file.path)" }
}

if (-not $Force) {
    $answer = Read-Host "Restore sẽ GHI ĐÈ PostgreSQL và storage hiện tại. Gõ RESTORE để tiếp tục"
    if ($answer -ne "RESTORE") { Write-Host "Đã hủy."; exit 1 }
}

Write-Host "Dừng backend và worker..."
& docker compose stop backend worker-core worker-ocr worker-embedding

Write-Host "Restore PostgreSQL..."
Invoke-Compose @("cp", (Join-Path $Source "postgres.dump"), "postgres:/tmp/oriental.dump")
Invoke-Compose @("exec", "-T", "postgres", "pg_restore", "-U", "oriental", "-d", "oriental", "--clean", "--if-exists", "--no-owner", "/tmp/oriental.dump")
Invoke-Compose @("exec", "-T", "postgres", "rm", "-f", "/tmp/oriental.dump")

Write-Host "Restore storage..."
foreach ($folder in @("originals", "pages", "crops")) {
    $from = Join-Path (Join-Path $Source "storage") $folder
    $to = Join-Path "storage" $folder
    New-Item -ItemType Directory -Force -Path $to | Out-Null
    if (Test-Path $from) {
        Get-ChildItem -Path $from -Force | Copy-Item -Destination $to -Recurse -Force
    }
}

$Collection = $Manifest.qdrant_collection
$Snapshot = Join-Path $Source "qdrant-$Collection.snapshot"
if (-not $SkipQdrant -and (Test-Path $Snapshot)) {
    Write-Host "Restore Qdrant collection $Collection..."
    & curl.exe --fail -sS -X POST "$QdrantUrl/collections/$Collection/snapshots/upload?priority=snapshot&wait=true" `
        -F "snapshot=@$Snapshot"
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Restore Qdrant thất bại. Chạy POST /api/v1/books/{id}/reindex để dựng lại từ PostgreSQL."
    }
}
else {
    Write-Warning "Không restore Qdrant. Chạy POST /api/v1/books/{id}/reindex để dựng lại vector từ chunk đã xác minh."
}

Write-Host "Khởi động backend và worker-core..."
Invoke-Compose @("--profile", "core", "up", "-d", "backend", "worker-core")
Write-Host "Restore hoàn tất. Worker OCR/embedding cần bật lại thủ công theo profile."
