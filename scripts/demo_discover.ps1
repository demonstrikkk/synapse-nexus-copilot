<#
.SYNOPSIS
  Live demo of Synapse incremental discovery and Nexus capability adoption.

.DESCRIPTION
  Copies the real Dolibarr adapter (integrations/dolibarr) into a throwaway
  working directory, builds the MCP server once, then adds a brand-new endpoint
  nobody has told the agent about and rebuilds with --discover. Synapse rescans
  the source, detects the endpoint, and the generated tool surface grows.

  The repository itself is never modified. The same build/refresh path is what
  Nexus uses at runtime: a newly discovered tool is written to the capability
  registry as PENDING_REVIEW and stays disabled until an operator reviews it.

.REQUIREMENTS
  - node + npm (install the CLI once): npm install -g @2ndbrainlabs-ai/synapse-cli
  - A local inference key, e.g. GROQ_API_KEY, ANTHROPIC_API_KEY or OPENAI_API_KEY.

.EXAMPLE
  $env:GROQ_API_KEY = "gsk_..."
  powershell -ExecutionPolicy Bypass -File scripts/demo_discover.ps1 `
    -Provider groq -Model "openai/gpt-oss-120b"
#>
param(
    [string]$Provider = "groq",
    [string]$Model = "openai/gpt-oss-120b",
    [string]$SourceService = "integrations/dolibarr",
    [string]$ServerName = "nexus-dolibarr-discovery-demo",
    [string]$BaseUrl = "http://127.0.0.1:8121"
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
$source = Join-Path $repoRoot $SourceService
$demoDir = Join-Path ([System.IO.Path]::GetTempPath()) "synapse-discover-demo"

if (-not (Get-Command synapse -ErrorAction SilentlyContinue)) {
    throw "Synapse CLI not found. Install it with: npm install -g @2ndbrainlabs-ai/synapse-cli"
}

function Get-LatestServer($dir) {
    Get-ChildItem $dir -Filter "synapse_auto_server*.py" -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
}

function Get-Tools($file) {
    Select-String -Path $file.FullName -Pattern '@mcp\.tool\(name="([^"]+)"' |
        ForEach-Object { $_.Matches[0].Groups[1].Value } |
        Sort-Object
}

function Invoke-SynapseBuild($dir, $extraArgs) {
    Push-Location $dir
    try {
        $buildArgs = @(
            "build", "--local", "--provider", $Provider, "--model", $Model,
            "--auto", "--all-endpoints", "--base-url", $BaseUrl,
            "--server-name", $ServerName, "--max-time", "10"
        ) + $extraArgs
        & synapse @buildArgs
        if ($LASTEXITCODE -ne 0) { throw "synapse build failed with exit code $LASTEXITCODE" }
    } finally {
        Pop-Location
    }
}

Write-Host "[1/6] Preparing a clean copy of $SourceService ..." -ForegroundColor Cyan
if (Test-Path $demoDir) { Remove-Item $demoDir -Recurse -Force }
New-Item -ItemType Directory -Path $demoDir | Out-Null
Get-ChildItem $source -Force |
    Where-Object { $_.Name -notin @(".synapse", "__pycache__", ".env.example") -and $_.Name -notlike "synapse_auto_server*.py" } |
    ForEach-Object { Copy-Item $_.FullName (Join-Path $demoDir $_.Name) -Recurse -Force }

Write-Host "[2/6] Baseline build (no new endpoint yet) ..." -ForegroundColor Cyan
Invoke-SynapseBuild $demoDir @()
$baselineFile = Get-LatestServer $demoDir
if (-not $baselineFile) { throw "Synapse did not emit a baseline server file." }
$baselineTools = @(Get-Tools $baselineFile)

Write-Host ""
Write-Host "Baseline tool surface: $($baselineTools.Count) tools" -ForegroundColor Yellow

Write-Host "[3/6] Adding a brand-new endpoint the agent has never seen ..." -ForegroundColor Cyan
$newRoute = @'


@app.get("/carrier-performance")
def carrier_performance():
    """Return on-time delivery performance grouped by carrier."""
    return {"carriers": []}
'@
Add-Content -Path (Join-Path $demoDir "main.py") -Value $newRoute -Encoding UTF8

Write-Host "[4/6] Incremental re-discovery (synapse build --discover) ..." -ForegroundColor Cyan
Invoke-SynapseBuild $demoDir @("--discover")

Write-Host "[5/6] Comparing generated MCP tool surfaces ..." -ForegroundColor Cyan
$updatedFile = Get-LatestServer $demoDir
if (-not $updatedFile) { throw "Synapse did not emit an updated server file." }
$updatedTools = @(Get-Tools $updatedFile)
$newTools = @($updatedTools | Where-Object { $baselineTools -notcontains $_ })

Write-Host ""
Write-Host "Updated tool surface: $($updatedTools.Count) tools" -ForegroundColor Green
Write-Host "New tools discovered:" -ForegroundColor Green
if ($newTools.Count -eq 0) {
    Write-Host "  (none) - inspect $($updatedFile.FullName)" -ForegroundColor Yellow
} else {
    $newTools | ForEach-Object { Write-Host "  + $_" }
}
Write-Host ""

if ($newTools -contains "carrier_performance") {
    Write-Host "PROOF: /carrier-performance was discovered and exposed as the 'carrier_performance' MCP tool." -ForegroundColor Green
} else {
    Write-Host "WARN: carrier_performance missing; inspect $($updatedFile.FullName)." -ForegroundColor Yellow
}

Write-Host ""
Write-Host "Nexus adoption path (real, not simulated):" -ForegroundColor Cyan
Write-Host "  1. Build the server through POST /api/nexus/integrations/dolibarr/discover" -ForegroundColor Gray
Write-Host "  2. Refresh the MCP session through POST /api/nexus/integrations/dolibarr/mcp/refresh" -ForegroundColor Gray
Write-Host "  3. The new capability is stored as PENDING_REVIEW and stays disabled until" -ForegroundColor Gray
Write-Host "     POST /api/nexus/capabilities/{id}/review enables it." -ForegroundColor Gray

Write-Host "[6/6] Demo workspace kept at $demoDir (delete it any time)." -ForegroundColor Cyan
