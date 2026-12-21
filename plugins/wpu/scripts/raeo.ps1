# AEO/GEO settings on the remote site (llms.txt and AI crawlers), keeping a rollback file.
#
#   powershell -File scripts/raeo.ps1 info                              read-only (php/aeo-info.php)
#   powershell -File scripts/raeo.ps1 llms <llms.txt>                   dry run: the text served at /llms.txt
#   powershell -File scripts/raeo.ps1 llms <llms.txt> apply             store it; saves sites/<slug>/aeo/rollback/llms-<time>.json
#   powershell -File scripts/raeo.ps1 llms off apply                    stop serving it
#   powershell -File scripts/raeo.ps1 bots <preset|names> [apply]       presets: allow-all, search-only, block-all
#   powershell -File scripts/raeo.ps1 restore <rollback.json> apply     put those values back
#
# Files come from this site's own folder only: llms.txt from sites/<slug>/aeo/ (.txt or .md), rollback files from
# sites/<slug>/aeo/rollback/. Before every apply the dry run runs first and its rollback is saved - so a lost answer
# never leaves a change without its undo. A restore saves a rollback too.
# Needs the permanent mu-plugin once per site (it outlives the bridge):
#   rfile.ps1 put "<plugin>/site-plugins/wpu-aeo.php" mu-plugins/wpu-aeo.php
# Draft llms.txt first with tools/seo/llms_txt.py; check with node audit/aeo.mjs before and after.
. "$PSScriptRoot\_remote.ps1"

if ($args.Count -lt 1) {
    Get-Content $PSCommandPath | Select-Object -Skip 1 -First 15 | ForEach-Object { $_ -replace '^# ?', '' }
    exit 2
}

function Invoke-WpuScript([string] $Rel, [string[]] $ScriptArgs) {
    $code = [IO.File]::ReadAllBytes((Join-Path $script:Root $Rel))
    return Invoke-Wpu -Route '/run' -Method 'POST' -TimeoutSec 300 -Body @{ code_b64 = [Convert]::ToBase64String($code); filename = (Split-Path $Rel -Leaf); args = @($ScriptArgs) }
}

# A file inside this site's folder (aeo\ or aeo\rollback\), with one of the extensions given; anything else is refused.
function Resolve-SiteFile([string] $Path, [string] $Sub, [string[]] $Ext) {
    $dir = [IO.Path]::GetFullPath((Join-Path $script:SiteDir $Sub)).TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
    $full = [IO.Path]::GetFullPath((Resolve-Path $Path -ErrorAction Stop).Path)
    if (-not $full.StartsWith($dir, [StringComparison]::OrdinalIgnoreCase) -or ($Ext -notcontains [IO.Path]::GetExtension($full).ToLower())) {
        Stop-Wpu ("Use a {0} file in {1} - other files are never sent to the site." -f ($Ext -join '/'), $dir)
    }
    return $full
}

function Save-Rollback([string] $Text, [string] $Name) {
    $m = [regex]::Match($Text, '(?m)^BEFORE_JSON (.*)$')
    if (-not $m.Success -or $m.Groups[1].Value -in @('{}', '[]')) { return }
    $dir = Join-Path $script:SiteDir 'aeo/rollback'
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    $file = Join-Path $dir ("{0}-{1}.json" -f $Name, (Get-Date -Format 'yyyyMMdd-HHmmss'))
    [IO.File]::WriteAllText($file, $m.Groups[1].Value, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "rollback -> $file" -ForegroundColor Yellow
}

$mode = $args[0].ToLower()
if ($mode -eq 'info') { Write-WpuResult (Invoke-WpuScript 'php/aeo-info.php' @()); exit 0 }

$apply = ($args -contains 'apply')
$sargs = @()
switch ($mode) {
    'llms' {
        if ($args.Count -lt 2) { Stop-Wpu 'llms needs sites/<slug>/aeo/llms.txt (or "off")' }
        if ($args[1] -eq 'off') {
            $sargs += 'llms_off'
        } else {
            $file = Resolve-SiteFile $args[1] 'aeo' @('.txt', '.md')
            $text = [IO.File]::ReadAllText($file, [Text.Encoding]::UTF8)
            $sargs += ('llms_b64=' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($text)))
        }
    }
    'bots' {
        if ($args.Count -lt 2) { Stop-Wpu 'bots needs a preset (allow-all, search-only, block-all) or names' }
        if ($args[1] -notmatch '^[A-Za-z0-9,_-]+$') { Stop-Wpu 'bots takes a preset or crawler names separated by commas' }
        $sargs += ('bots=' + $args[1])
    }
    'restore' {
        if ($args.Count -lt 2) { Stop-Wpu 'restore needs a rollback json file' }
        if (-not $apply) { Stop-Wpu 'restore writes to the live site: add apply' }
        $file = Resolve-SiteFile $args[1] 'aeo/rollback' @('.json')
        $json = [IO.File]::ReadAllText($file)
        $sargs += ('restore_b64=' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json)))
    }
    default { Stop-Wpu "unknown command '$mode' (info, llms, bots, restore)" }
}

# The dry run always runs first. Before an apply its rollback is saved, so the undo exists before anything changes.
$dry = Invoke-WpuScript 'php/aeo-apply.php' $sargs
if (-not $apply) {
    Write-Host (([string]$dry.output) -replace '(?m)^BEFORE_JSON .*$', '').TrimEnd()
    if (-not $dry.ok) { exit 1 }
    exit 0
}
if (-not $dry.ok -or ([string]$dry.output) -notmatch '(?m)^BEFORE_JSON ') {
    Write-Host ([string]$dry.output).TrimEnd()
    Stop-Wpu 'the dry run did not pass, so nothing was applied'
}
Save-Rollback ([string]$dry.output) $mode

$r = Invoke-WpuScript 'php/aeo-apply.php' ($sargs + 'apply')
Write-Host (([string]$r.output) -replace '(?m)^BEFORE_JSON .*$', '').TrimEnd()
if (-not $r.ok) { exit 1 }
