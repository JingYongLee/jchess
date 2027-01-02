#!/usr/bin/env pwsh
<#
.SYNOPSIS
  Optional Authenticode signing & verification wrapper for Windows Desktop binaries and installers.
  Mode 'none' is a clean no-op preserving unsigned preview builds.
#>
param(
  [Parameter(Mandatory = $true)]
  [string]$Path,
  [ValidateSet("none", "signtool-pfx", "signtool-store", "external")]
  [string]$Mode = "none",
  [string]$ExternalCommand = "",
  [string]$ExpectedPublisher = "",
  [string]$TimestampUrl = "http://timestamp.digicert.com"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true

if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
  throw "FAIL: signing target does not exist: $Path"
}
if ($Path -match "[\r\n\0]") {
  throw "FAIL: invalid control character in signing path"
}

if ($Mode -eq "none") {
  Write-Host "SKIP: SigningMode=none; keeping unsigned preview artifact ($Path)"
  exit 0
}

function Resolve-SignTool {
  $cmd = Get-Command signtool.exe -ErrorAction SilentlyContinue
  if ($null -ne $cmd) {
    return $cmd.Source
  }
  $kitsRoot = "${env:ProgramFiles(x86)}\Windows Kits\10\bin"
  if (Test-Path -LiteralPath $kitsRoot -PathType Container) {
    $found = Get-ChildItem -Path $kitsRoot -Filter "signtool.exe" -Recurse -ErrorAction SilentlyContinue |
      Where-Object { $_.FullName -match "\\x64\\signtool\.exe$" } |
      Sort-Object FullName -Descending |
      Select-Object -First 1
    if ($null -ne $found) {
      return $found.FullName
    }
  }
  throw "FAIL: signtool.exe not found on PATH or Windows 10 SDK"
}

function Assert-ValidSignature([string]$TargetPath, [string]$SignToolExe, [string]$PublisherFilter) {
  $sig = Get-AuthenticodeSignature -FilePath $TargetPath
  if ($sig.Status -ne "Valid") {
    throw "FAIL: Authenticode signature invalid on $TargetPath (Status=$($sig.Status), Message=$($sig.StatusMessage))"
  }
  if ($null -eq $sig.TimeStamperCertificate) {
    throw "FAIL: Authenticode signature on $TargetPath is missing RFC3161 timestamp"
  }
  if (-not [string]::IsNullOrWhiteSpace($PublisherFilter)) {
    $subj = [string]$sig.SignerCertificate.Subject
    if ($subj -notlike "*$PublisherFilter*") {
      throw "FAIL: Authenticode signer '$subj' does not match expected publisher '$PublisherFilter'"
    }
  }
  & $SignToolExe verify /pa /v /all $TargetPath
  if ($LASTEXITCODE -ne 0) {
    throw "FAIL: signtool verify failed on $TargetPath (exit $LASTEXITCODE)"
  }
  Write-Host "OK: verified Authenticode signature + timestamp on $TargetPath"
}

$SignTool = Resolve-SignTool

if ($Mode -eq "signtool-pfx") {
  $tempPfx = ""
  try {
    $pfxPath = [string]$env:JCHESS_WIN_CERT_PFX
    if ([string]::IsNullOrWhiteSpace($pfxPath) -and -not [string]::IsNullOrWhiteSpace($env:JCHESS_WIN_CERT_PFX_BASE64)) {
      $tempPfx = Join-Path ([System.IO.Path]::GetTempPath()) ("jchess-cert-" + [Guid]::NewGuid().ToString("N") + ".pfx")
      $rawBytes = [Convert]::FromBase64String($env:JCHESS_WIN_CERT_PFX_BASE64.Trim())
      [System.IO.File]::WriteAllBytes($tempPfx, $rawBytes)
      $pfxPath = $tempPfx
    }
    if ([string]::IsNullOrWhiteSpace($pfxPath) -or -not (Test-Path -LiteralPath $pfxPath -PathType Leaf)) {
      throw "FAIL: signtool-pfx requires JCHESS_WIN_CERT_PFX or JCHESS_WIN_CERT_PFX_BASE64"
    }
    $pfxPassword = [string]$env:JCHESS_WIN_CERT_PASSWORD
    $args = @("sign", "/fd", "SHA256", "/td", "SHA256", "/tr", $TimestampUrl, "/f", $pfxPath, "/d", "JChess")
    if (-not [string]::IsNullOrEmpty($pfxPassword)) {
      $args += @("/p", $pfxPassword)
    }
    $args += $Path
    & $SignTool @args
    if ($LASTEXITCODE -ne 0) {
      throw "FAIL: signtool sign (pfx) exited with status $LASTEXITCODE"
    }
  } finally {
    if (-not [string]::IsNullOrEmpty($tempPfx) -and (Test-Path -LiteralPath $tempPfx)) {
      Remove-Item -LiteralPath $tempPfx -Force -ErrorAction SilentlyContinue
    }
  }
  Assert-ValidSignature -TargetPath $Path -SignToolExe $SignTool -PublisherFilter $ExpectedPublisher
  exit 0
}

if ($Mode -eq "signtool-store") {
  $thumb = [string]$env:JCHESS_WIN_CERT_THUMBPRINT
  if ([string]::IsNullOrWhiteSpace($thumb)) {
    throw "FAIL: signtool-store requires JCHESS_WIN_CERT_THUMBPRINT"
  }
  & $SignTool sign /fd SHA256 /td SHA256 /tr $TimestampUrl /sha1 $thumb /d "JChess" $Path
  if ($LASTEXITCODE -ne 0) {
    throw "FAIL: signtool sign (store) exited with status $LASTEXITCODE"
  }
  Assert-ValidSignature -TargetPath $Path -SignToolExe $SignTool -PublisherFilter $ExpectedPublisher
  exit 0
}

if ($Mode -eq "external") {
  if ([string]::IsNullOrWhiteSpace($ExternalCommand)) {
    throw "FAIL: external signing mode requires -ExternalCommand"
  }
  $exeToken = $ExternalCommand.Trim()
  if (-not (Test-Path -LiteralPath $exeToken -PathType Leaf)) {
    throw "FAIL: external signing command must be an executable file path (got '$exeToken')"
  }
  & $exeToken $Path
  if ($LASTEXITCODE -ne 0) {
    throw "FAIL: external signing command exited with status $LASTEXITCODE"
  }
  Assert-ValidSignature -TargetPath $Path -SignToolExe $SignTool -PublisherFilter $ExpectedPublisher
  exit 0
}
