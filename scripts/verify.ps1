#requires -Version 7.4
[CmdletBinding()]
param(
  [ValidateSet('all', 'format', 'rootwhitelist', 'lint', 'stylelint', 'typecheck', 'test', 'deadcode', 'dupes', 'docs', 'scriptbaseline')]
  [string]$Only = 'all'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
# Manual $LASTEXITCODE checks below are the single source of truth for failures.
$PSNativeCommandUseErrorActionPreference = $false

$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $repoRoot
try {
  $node = (Get-Command node -ErrorAction Stop).Source
  $pwsh = (Get-Command pwsh -ErrorAction Stop).Source
  $vp = Join-Path $repoRoot 'node_modules/vite-plus/dist/bin.js'
  $oxlint = Join-Path $repoRoot 'node_modules/oxlint/bin/oxlint'
  $stylelint = Join-Path $repoRoot 'node_modules/stylelint/bin/stylelint.mjs'
  $tsc = Join-Path $repoRoot 'node_modules/typescript/bin/tsc'
  $knip = Join-Path $repoRoot 'node_modules/knip/bin/knip.js'
  $jscpd = Join-Path $repoRoot 'node_modules/jscpd/run-jscpd.js'

  function Invoke-Step {
    param(
      [string]$Name,
      [scriptblock]$Body
    )
    if ($Only -ne 'all' -and $Only -ne $Name) { return }
    Write-Host "==> $Name" -ForegroundColor Cyan
    & $Body
    if ($LASTEXITCODE -ne 0) {
      Write-Host "verify failed at '$Name' (exit $LASTEXITCODE)" -ForegroundColor Red
      Pop-Location
      exit $LASTEXITCODE
    }
  }

  # Cheapest checks first, so a style or type slip fails in seconds rather than
  # after the whole suite has run.
  Invoke-Step 'format' { & $node $vp fmt src tests scripts --check }
  Invoke-Step 'rootwhitelist' { & $pwsh -NoLogo -NoProfile -File 'scripts/check-root-whitelist.ps1' }
  Invoke-Step 'scriptbaseline' { & $pwsh -NoLogo -NoProfile -File 'scripts/check-script-baseline.ps1' }
  Invoke-Step 'lint' { & $node $oxlint src scripts --deny-warnings }
  Invoke-Step 'stylelint' { & $node $stylelint 'src/**/*.css' }
  Invoke-Step 'typecheck' { & $node $tsc --noEmit }
  Invoke-Step 'test' { & $node $vp test --coverage }
  Invoke-Step 'deadcode' { & $node $knip }
  Invoke-Step 'dupes' { & $node $jscpd src }
  Invoke-Step 'docs' { & $node (Join-Path $PSScriptRoot 'docs-verify.mjs') all }

  Write-Host 'verify passed' -ForegroundColor Green
}
finally {
  Pop-Location
}
