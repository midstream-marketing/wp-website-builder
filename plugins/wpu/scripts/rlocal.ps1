# Location pages from /wpu:local onto the site as DRAFTS, through the bridge's typed tools and /seo route.
#
#   powershell -File scripts/rlocal.ps1 push <manifest.json>              dry run: what would be created; checks the site
#   powershell -File scripts/rlocal.ps1 push <manifest.json> apply        new pages as drafts, with SEO fields + schema
#   powershell -File scripts/rlocal.ps1 publish <manifest.json> apply     publish them, then update our areas page's links
#   powershell -File scripts/rlocal.ps1 undo <manifest.json> apply        trash this build's pages, put SEO + areas page back
#
# manifest.json comes from:  python tools/seo/local_pages.py build   (sites/<slug>/local/build/<run>/manifest.json)
# receipt.json, next to it, records every page id and change id. It is saved after EACH step, so a run that stops
# halfway can simply be run again: pages already created are not created twice.
# push changes nothing that is public: drafts only. Our areas page, if it already exists, is changed at publish.
# Schema is printed by the permanent mu-plugin site-plugins/wpu-seo-schema.php (install it once per site).
. "$PSScriptRoot\_remote.ps1"

if ($args.Count -lt 2) {
    Get-Content $PSCommandPath | Select-Object -Skip 1 -First 12 | ForEach-Object { $_ -replace '^# ?', '' }
    exit 2
}

$mode  = ([string]$args[0]).ToLower()
$apply = ($args.Count -ge 3 -and [string]$args[2] -eq 'apply')
$file  = (Resolve-Path -LiteralPath ([string]$args[1]) -ErrorAction SilentlyContinue)
if (-not $file) { Stop-Wpu "$($args[1]) not found" }
$file = $file.Path
$buildDir = Split-Path $file -Parent
$utf8 = New-Object System.Text.UTF8Encoding($false)
try { $m = [IO.File]::ReadAllText($file) -replace "^$([char]0xFEFF)", '' | ConvertFrom-Json } catch { Stop-Wpu "not valid JSON: $($_.Exception.Message)" }
if (-not $m.run -or $null -eq $m.pages) { Stop-Wpu "$file is not a build manifest (make one with tools/seo/local_pages.py build)" }
if ($m.site -and $m.site -ne $script:Site.Slug) { Stop-Wpu "this build is for site '$($m.site)', but WPU_SITE is '$($script:Site.Slug)'" }

$receiptPath = Join-Path $buildDir 'receipt.json'
function Read-Receipt([string] $Path) { [IO.File]::ReadAllText($Path) -replace "^$([char]0xFEFF)", '' | ConvertFrom-Json }
if (Test-Path $receiptPath) { $rc = Read-Receipt $receiptPath }
else { $rc = [pscustomobject]@{ run = $m.run; site = $script:Site.Slug; created = @(); updated = @(); seo = @(); published = @() } }
foreach ($k in 'created', 'updated', 'seo', 'published', 'pending', 'seo_before') { if ($null -eq $rc.$k) { $rc | Add-Member -NotePropertyName $k -NotePropertyValue @() -Force } }
function Save-Receipt { [IO.File]::WriteAllText($receiptPath, ($rc | ConvertTo-Json -Depth 20), $utf8) }
function Get-Created([string] $Slug) { @($rc.created | Where-Object { $_.slug -eq $Slug -and -not $_.undone }) | Select-Object -First 1 }
function Test-Done($List, [int] $Id) { [bool](@($List) | Where-Object { [int]$_.id -eq $Id -and -not $_.undone }) }

# One bridge tool call. "apply" goes in the address, as in rtool.ps1. Returns the result or stops with the reason.
function Invoke-Tool([string] $Tool, $ToolArgs, [switch] $Apply) {
    $body = (@{ tool = $Tool; args = $ToolArgs } | ConvertTo-Json -Depth 30 -Compress)
    $route = if ($Apply) { '/tool?apply=1' } else { '/tool' }
    $r = Invoke-Wpu -Route $route -Method 'POST' -TimeoutSec 300 -Body $body -RawJson
    if (-not $r.ok) {
        Save-Receipt
        Stop-Wpu "$Tool failed: $($r.error)  (receipt kept: $receiptPath)"
    }
    return $r.result
}

# The site's URL for a path in the manifest, compared without scheme or trailing slash.
function Get-UrlKey([string] $Url) { (($Url -replace '^https?://', '') -replace '/+$', '').ToLower() }
$base = [string]$m.base_url

# SEO fields and schema for some pages. Every field present is sent, schema included: a one-node schema list must
# not be mistaken for an empty value.
# A page this build did not create (our areas page from an earlier build) has its current values saved in the
# receipt BEFORE they are changed. undo puts those back: the bridge's own backup reference comes in the answer, and an
# answer lost to a dropped connection would otherwise leave nothing to undo with (and a re-run would back up OUR values).
function Set-Seo($Pairs) {
    $items = @()
    foreach ($pair in $Pairs) {
        $ours = [bool](@($rc.created) | Where-Object { [int]$_.id -eq [int]$pair.Id })
        if (-not $ours -and -not (@($rc.seo_before) | Where-Object { [int]$_.id -eq [int]$pair.Id })) {
            $now = (Invoke-Tool 'content_get' @{ id = [int]$pair.Id; include_content = $false }).seo
            $keep = [ordered]@{}
            foreach ($f in 'title', 'description', 'focus_keyword', 'schema') { $keep[$f] = $now.$f }
            $rc.seo_before = @($rc.seo_before) + [pscustomobject]@{ id = [int]$pair.Id; values = [pscustomobject]$keep }
            Save-Receipt
        }
        $it = [ordered]@{ id = [int]$pair.Id }
        foreach ($prop in $pair.Seo.PSObject.Properties) {
            if ($prop.Name -notin 'title', 'description', 'focus_keyword', 'schema') { continue }
            $v = $prop.Value
            if ($null -eq $v -or ($v -is [string] -and $v -eq '')) { continue }
            $it[$prop.Name] = $v
        }
        $items += $it
    }
    if (-not $items.Count) { return }
    $body = (@{ items = $items; apply = $true } | ConvertTo-Json -Depth 30 -Compress)
    $s = Invoke-Wpu -Route '/seo' -Method 'POST' -TimeoutSec 300 -Body $body -RawJson
    foreach ($res in @($s.results)) {
        if ($res.ok) { $rc.seo = @($rc.seo) + [pscustomobject]@{ id = [int]$res.id; backup_ref = $s.backup_ref } }
        else { Write-Host ("  SEO for #{0} failed: {1}" -f $res.id, $res.error) -ForegroundColor Red }
    }
    Save-Receipt
    Write-Host ("  SEO fields and schema set on {0} page(s) via {1}{2}" -f @($s.results | Where-Object { $_.ok }).Count, $s.seo_plugin, $(if ($s.backup_ref) { "  (backup $($s.backup_ref))" } else { '' })) -ForegroundColor Green
}

# Every page on the site (any status but trash), by slug.
function Get-SitePages {
    $pages = @{}
    $n = 1
    do {
        $r = Invoke-Tool 'content_list' @{ post_type = 'page'; per_page = 100; page = $n }
        foreach ($i in @($r.items)) { $pages[[string]$i.slug] = $i }
        $n++
    } while ($n -le [int]$r.pages)
    return $pages
}

# A create whose answer never came back (the connection dropped) may still have made the draft. Each create is noted
# in "pending" BEFORE it is sent; here a pending slug that exists as a draft with the same title, and that the bridge's
# own change log says it created, is taken into the receipt with its undo id - so it is neither made twice nor lost.
function Resolve-Pending($SitePages) {
    $left = @()
    $log = $null
    foreach ($p in @($rc.pending)) {
        if ((Get-Created $p.slug)) { continue }
        $page = $SitePages[[string]$p.slug]
        if (-not $page) { continue }                      # the create never happened: it will simply be sent again
        if ($null -eq $log) { $log = @((Invoke-Tool 'changes_list' @{ limit = 200 }).changes) }
        $change = $log | Where-Object { $_.tool -eq 'content_create' -and -not $_.undone -and ([string]$_.summary).StartsWith("Created page #$($page.id) ") } | Select-Object -First 1
        if ($page.status -eq 'draft' -and $page.title -eq $p.title -and $change) {
            $c = [pscustomobject]@{ slug = $p.slug; id = [int]$page.id; change_id = $change.id; preview = $null; path = $p.path; kind = $p.kind; recovered = $true }
            $rc.created = @($rc.created) + $c
            Write-Host ("  recovered #{0} {1} - made by the run that lost its connection" -f $c.id, $c.slug) -ForegroundColor Yellow
        } else { $left += $p }
    }
    $rc.pending = @($left)
    Save-Receipt
}

# Note a create before it is sent; clear the note once the answer is in the receipt.
function Add-Pending($Item, [string] $Kind) {
    $rc.pending = @(@($rc.pending) | Where-Object { $_.slug -ne $Item.slug }) + [pscustomobject]@{ slug = $Item.slug; title = $Item.title; path = $Item.path; kind = $Kind }
    Save-Receipt
}
function Clear-Pending([string] $Slug) { $rc.pending = @(@($rc.pending) | Where-Object { $_.slug -ne $Slug }) }

# What must be true on the site before anything is created.
function Test-Site {
    $problems = @()
    $seo = Invoke-Wpu -Route '/seo?types=wpu_probe'
    if (-not $seo.writable) { $problems += "no SEO plugin the bridge can write to (found: $($seo.seo_plugin)). Install and set up Rank Math or Yoast first - titles, descriptions and the schema are written through it." }

    # Slugs: pages (any status) and media. WordPress only makes a slug unique when a page is PUBLISHED, so a clash
    # would surface later as "-2" and the links would point at the wrong page.
    $site = Get-SitePages
    Resolve-Pending $site
    $taken = @{}
    foreach ($k in $site.Keys) { $taken[$k] = "page #$($site[$k].id), $($site[$k].status)" }
    $want = @($m.pages)
    if ($hub.action -eq 'create') { $want += $hub }
    foreach ($p in $want) {
        if ((Get-Created $p.slug)) { continue }
        if ($taken.ContainsKey([string]$p.slug)) { $problems += "slug $($p.slug) is already used by $($taken[[string]$p.slug]). If it is a draft left by an interrupted run, trash it in WordPress; otherwise rename the page in plan.json and build again." ; continue }
        $media = Invoke-Tool 'media_list' @{ search = ([string]$p.slug -replace '-', ' '); per_page = 100 }
        foreach ($a in @($media.items)) {
            $as = (([string]$a.title).ToLower() -replace '[^a-z0-9]+', '-').Trim('-')
            if ($as -eq [string]$p.slug) { $problems += "slug $($p.slug) is already used by an image or file in the Media Library (#$($a.id) $($a.title)). Rename the page in plan.json, or rename the file's title." }
        }
    }

    # The client's own areas page must be where the links expect it.
    if ($hub.action -eq 'manual') {
        $h = Invoke-Tool 'content_get' @{ id = [int]$hub.id; include_content = $false }
        if ($h.slug -ne $hub.slug -or [int]$h.parent -ne 0) {
            $problems += "the client's areas page #$($hub.id) is at $($h.url), but the pages link to /$($hub.slug)/. Set hub.slug in plan.json to its slug (it must be a top-level page), build again."
        }
    }
    return $problems
}

$hub = $m.hub

switch ($mode) {

    'push' {
        Write-Host ("{0} - build {1} on {2}" -f $(if ($apply) { 'APPLY' } else { 'DRY RUN' }), $m.run, $script:Cfg.remote.url) -ForegroundColor $(if ($apply) { 'Yellow' } else { 'DarkGray' })
        switch ($hub.action) {
            'create' { Write-Host ("  areas page   {0,-40} {1}" -f $hub.path, $(if (Get-Created $hub.slug) { 'already created #' + (Get-Created $hub.slug).id } else { 'create as draft' })) }
            'update' { Write-Host ("  areas page   #{0,-39} new links - changed at publish, not now" -f $hub.id) }
            'manual' { Write-Host ("  areas page   #{0} is the client's own page - add the links by hand (listed in the manifest)" -f $hub.id) }
        }
        foreach ($p in @($m.pages)) {
            $c = Get-Created $p.slug
            Write-Host ("  page         {0,-40} {1}" -f $p.path, $(if ($c) { "already created #$($c.id)" } else { 'create as draft' }))
        }
        $problems = @(Test-Site)
        if ($problems.Count) { Stop-Wpu ("not ready:`n  - " + ($problems -join "`n  - ")) }
        if (-not $apply) {
            Write-Host ''
            Write-Host "Site checks passed. Nothing changed. Read the previews in $(Join-Path $buildDir 'preview'), then add 'apply'." -ForegroundColor DarkGray
            exit 0
        }

        # 1. the areas page first, so the location pages can sit under it
        $hubId = $null
        if ($hub.action -eq 'manual' -or $hub.action -eq 'update') { $hubId = [int]$hub.id }
        elseif ($hub.action -eq 'create') {
            $c = Get-Created $hub.slug
            if (-not $c) {
                Add-Pending $hub 'hub'
                $r = Invoke-Tool 'content_create' @{ post_type = 'page'; title = $hub.title; slug = $hub.slug; content = $hub.content; excerpt = $hub.excerpt; status = 'draft' } -Apply
                $c = [pscustomobject]@{ slug = $hub.slug; id = [int]$r.id; change_id = $r.change_id; preview = $r.preview; path = $hub.path; kind = 'hub' }
                $rc.created = @($rc.created) + $c
                Clear-Pending $hub.slug
                Save-Receipt
                Write-Host ("  created areas page #{0}  {1}" -f $c.id, $c.preview) -ForegroundColor Green
                foreach ($w in @($r.warnings)) { if ($w) { Write-Host "    warning: $w" -ForegroundColor Yellow } }
            }
            $hubId = [int]$c.id
        }

        # 2. the location pages
        foreach ($p in @($m.pages)) {
            if (Get-Created $p.slug) { continue }
            $a = @{ post_type = 'page'; title = $p.title; slug = $p.slug; content = $p.content; excerpt = $p.excerpt; status = 'draft' }
            if ($m.parent_hub -and $hubId) { $a.parent = $hubId }
            Add-Pending $p 'page'
            $r = Invoke-Tool 'content_create' $a -Apply
            $c = [pscustomobject]@{ slug = $p.slug; id = [int]$r.id; change_id = $r.change_id; preview = $r.preview; path = $p.path; kind = 'page' }
            $rc.created = @($rc.created) + $c
            Clear-Pending $p.slug
            Save-Receipt
            Write-Host ("  created #{0}  {1}  {2}" -f $c.id, $p.path, $c.preview) -ForegroundColor Green
            foreach ($w in @($r.warnings)) { if ($w) { Write-Host "    warning: $w" -ForegroundColor Yellow } }
        }

        # 3. SEO fields and schema for the pages created here that do not have them yet
        $pairs = @()
        foreach ($p in @($m.pages) + $(if ($hub.action -eq 'create') { @($hub) } else { @() })) {
            $c = Get-Created $p.slug
            if ($c -and -not (Test-Done $rc.seo ([int]$c.id))) { $pairs += [pscustomobject]@{ Id = [int]$c.id; Seo = $p.seo } }
        }
        Set-Seo $pairs
        Write-Host ''
        Write-Host "Drafts only - nothing public changed. receipt: $receiptPath" -ForegroundColor Cyan
        Write-Host 'Open each preview link, then publish with:  rlocal.ps1 publish <manifest> apply   (undo:  rlocal.ps1 undo <manifest> apply)' -ForegroundColor DarkGray
    }

    'publish' {
        $pages = @($rc.created | Where-Object { -not $_.undone -and $_.kind -ne 'hub' -and -not (@($rc.published) -contains [int]$_.id) })
        $hubC  = @($rc.created | Where-Object { -not $_.undone -and $_.kind -eq 'hub' -and -not (@($rc.published) -contains [int]$_.id) })
        $hubUpdate = ($hub.action -eq 'update' -and -not (Test-Done $rc.updated ([int]$hub.id)))
        $hubSeo = ($hub.action -eq 'update' -and -not (Test-Done $rc.seo ([int]$hub.id)))
        if (-not ($pages.Count + $hubC.Count) -and -not $hubUpdate -and -not $hubSeo) { Write-Host 'Nothing to publish: no drafts from this build (run push ... apply first).'; exit 0 }
        foreach ($c in $pages + $hubC) { Write-Host ("  publish #{0}  {1}" -f $c.id, $c.path) }
        if ($hubUpdate) { Write-Host ("  then update the areas page #{0} with links to the new pages" -f $hub.id) }
        if (-not $apply) { Write-Host ''; Write-Host "Dry run - add 'apply' once the member has approved the previews." -ForegroundColor DarkGray; exit 0 }

        # Location pages first, the areas page last: its links never point at a page that is not live yet.
        foreach ($c in $pages + $hubC) {
            $r = Invoke-Tool 'content_update' @{ id = [int]$c.id; status = 'publish' } -Apply
            $rc.published = @($rc.published) + [int]$c.id
            Save-Receipt
            $expect = "$base$($c.path)"
            if ($c.path -and (Get-UrlKey $r.url) -ne (Get-UrlKey $expect)) {
                Stop-Wpu ("#{0} was published at {1}, not {2} - WordPress changed its address (another page or file uses that slug). The links to it are wrong. Fix the slug in WordPress, or undo this build: rlocal.ps1 undo <manifest> apply" -f $c.id, $r.url, $expect)
            }
            Write-Host ("  published #{0}  {1}" -f $c.id, $r.url) -ForegroundColor Green
        }
        if ($hubUpdate) {
            $r = Invoke-Tool 'content_update' @{ id = [int]$hub.id; title = $hub.title; excerpt = $hub.excerpt; content = $hub.content } -Apply
            $rc.updated = @($rc.updated) + [pscustomobject]@{ id = [int]$hub.id; change_id = $r.change_id; what = 'areas page links' }
            Save-Receipt
            Write-Host ("  updated areas page #{0}" -f $hub.id) -ForegroundColor Green
        }
        # its SEO fields: also retried here when an earlier publish stopped after the links went in
        if ($hubSeo -and (Test-Done $rc.updated ([int]$hub.id))) { Set-Seo @([pscustomobject]@{ Id = [int]$hub.id; Seo = $hub.seo }) }
        Write-Host ''
        Write-Host 'Now check the live pages:  node audit/local.mjs' -ForegroundColor Cyan
    }

    'undo' {
        # An areas page made by this build may carry later builds' pages (links, or as their parent).
        $ourHub = @($rc.created | Where-Object { -not $_.undone -and $_.kind -eq 'hub' })
        if ($ourHub.Count) {
            $later = @()
            foreach ($other in Get-ChildItem (Split-Path $buildDir -Parent) -Directory) {
                $orc = Join-Path $other.FullName 'receipt.json'
                # by folder name: the same folder can be spelled with a short (8.3) or a long path
                if ($other.Name -eq (Split-Path $buildDir -Leaf) -or -not (Test-Path $orc)) { continue }
                if (@((Read-Receipt $orc).created | Where-Object { -not $_.undone }).Count) { $later += $other.Name }
            }
            if ($later.Count) { Stop-Wpu ("this build made the areas page, and build(s) $($later -join ', ') still have pages that link to it. Undo those first.") }
        }
        # Pages whose SEO values were saved first get exactly those back; the bridge's backups cover the rest.
        $saved = @($rc.seo_before | Where-Object { -not $_.undone })
        $savedIds = @($saved | ForEach-Object { [int]$_.id })
        $seoRefs = @(@($rc.seo) | Where-Object { -not $_.undone -and $_.backup_ref -and -not ($savedIds -contains [int]$_.id) } | ForEach-Object { $_.backup_ref } | Select-Object -Unique)
        $upd = @($rc.updated | Where-Object { -not $_.undone })
        $cre = @($rc.created | Where-Object { -not $_.undone })
        foreach ($b in $saved) { Write-Host ("  SEO restore    #{0} (the values saved before this build changed them)" -f $b.id) }
        foreach ($ref in $seoRefs) { Write-Host "  SEO rollback   $ref" }
        foreach ($u in $upd) { Write-Host ("  undo update    #{0} ({1})" -f $u.id, $u.what) }
        foreach ($c in $cre) { Write-Host ("  trash          #{0} {1}" -f $c.id, $c.slug) }
        if (-not ($saved.Count + $seoRefs.Count + $upd.Count + $cre.Count)) { Write-Host 'Nothing to undo.'; exit 0 }
        if (-not $apply) { Write-Host ''; Write-Host "Dry run - add 'apply'." -ForegroundColor DarkGray; exit 0 }
        foreach ($b in $saved) {
            $item = [ordered]@{ id = [int]$b.id }
            foreach ($f in 'title', 'description', 'focus_keyword', 'schema') { $item[$f] = $b.values.$f }   # null clears
            $body = (@{ items = @($item); apply = $true } | ConvertTo-Json -Depth 30 -Compress)
            $s = Invoke-Wpu -Route '/seo' -Method 'POST' -TimeoutSec 300 -Body $body -RawJson
            if (-not @($s.results)[0].ok) { Save-Receipt; Stop-Wpu "restoring the SEO fields of #$($b.id) failed: $(@($s.results)[0].error)" }
            $b | Add-Member -NotePropertyName undone -NotePropertyValue $true -Force
            foreach ($e in @($rc.seo | Where-Object { [int]$_.id -eq [int]$b.id })) { $e | Add-Member -NotePropertyName undone -NotePropertyValue $true -Force }
            Save-Receipt
        }
        foreach ($ref in $seoRefs) {
            $null = Invoke-Wpu -Route '/seo/rollback' -Method 'POST' -Body @{ ref = [string]$ref }
            foreach ($s in @($rc.seo | Where-Object { $_.backup_ref -eq $ref })) { $s | Add-Member -NotePropertyName undone -NotePropertyValue $true -Force }
            Save-Receipt
        }
        foreach ($u in $upd) {
            $null = Invoke-Tool 'change_undo' @{ change_id = [string]$u.change_id } -Apply
            $u | Add-Member -NotePropertyName undone -NotePropertyValue $true -Force
            Save-Receipt
        }
        foreach ($c in $cre) {
            $null = Invoke-Tool 'change_undo' @{ change_id = [string]$c.change_id } -Apply
            $c | Add-Member -NotePropertyName undone -NotePropertyValue $true -Force
            Save-Receipt
            Write-Host ("  trashed #{0} {1}" -f $c.id, $c.slug) -ForegroundColor Green
        }
        Write-Host 'Undone. The trashed pages stay in WordPress > Pages > Trash for 30 days.' -ForegroundColor Cyan
    }

    default { Stop-Wpu "unknown mode '$mode' - push, publish or undo" }
}
