#requires -Version 7.4
[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Push-Location -LiteralPath $repoRoot
try {
  $pwsh = (Get-Command pwsh -ErrorAction Stop).Source

  & $pwsh -NoLogo -NoProfile -File 'scripts/hooks/lint-staged.ps1'
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

  & $pwsh -NoLogo -NoProfile -File 'scripts/verify.ps1' -Only typecheck
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
  Pop-Location
}
