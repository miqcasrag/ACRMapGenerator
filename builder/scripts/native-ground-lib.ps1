# fork extension (IR stages, ACRMapGenerator): the native ground (the game's own tiling textures instead of the aerial
# imagery; tools/acr-ref/NativeGround.cs, config/native-ground.toml) from the spec to stage-build.
#   gen-ir-spec.ps1 -NativeGround "on" | "key=value;key=value|value;..."  ->  the spec's NativeGround (ConvertTo-NativeGroundSpec)
#   mods/additive/build.ps1: the spec's NativeGround -> a copy of config/native-ground.toml with the stage's values as
#   [stage] (New-NativeGroundConfig) -> stage-build --visuals-native-ground <that file>, and no ground bake.
# Keys are config/native-ground.toml's [native_ground] keys (seed, tile_scale, patch_m, slope_rock_deg, class_grass,
# codes_verge, ...); a value with "|" is a list (class_*, codes_* are always lists); numbers are read invariantly.

function ConvertTo-NativeGroundSpec([string]$Text) {
    $ng = [ordered]@{ Enabled = $true }
    if ($Text -in @('on', '1', 'true')) { return $ng }
    $inv = [Globalization.CultureInfo]::InvariantCulture
    foreach ($pair in $Text.Split(';', [StringSplitOptions]::RemoveEmptyEntries)) {
        $kv = $pair.Split('=', 2)
        $key = $kv[0].Trim()
        if ($kv.Count -ne 2 -or $key -notmatch '^[a-z][a-z0-9_]*$') { throw "-NativeGround: '$pair' is not key=value (keys of config/native-ground.toml)" }
        $items = @($kv[1].Split('|', [StringSplitOptions]::RemoveEmptyEntries) | ForEach-Object {
            $v = $_.Trim(); $d = 0.0
            if ([double]::TryParse($v, [Globalization.NumberStyles]::Float, $inv, [ref]$d)) { $d } else { $v }
        })
        foreach ($s in $items | Where-Object { $_ -is [string] }) {
            if ($s -match '["#\[\]\r\n]') { throw "-NativeGround: $key value '$s' may not hold quotes, # or brackets" }
        }
        $ng[$key] = if ($key -match '^(class|codes)_' -or $items.Count -gt 1) { , $items } else { $items[0] }
    }
    return $ng
}

# config/visuals.toml [dr2_textures] relief_mic_template as a legacy-folder path (acr\Content\...): read there, so the
# extraction below follows the config (mods\stage\build.ps1 and the launcher keep their own copy: upstream files)
function Get-ReliefTemplate([string]$Root, [string]$Key = 'relief_mic_template') {
    $toml = Get-Content (Join-Path $Root 'config\visuals.toml')
    $line = $toml | Where-Object { $_ -match "^\s*$Key\s*=\s*`"/Game/([^`"]+)`"" } | Select-Object -First 1
    if (-not $line -or $line -notmatch '"/Game/([^"]+)"') { throw "no $Key in config\visuals.toml" }
    return 'acr\Content\' + ($Matches[1] -replace '/', '\')
}

# The relief's MIC template (config/visuals.toml [dr2_textures] relief_mic_template) in the stage legacy folder: a work
# folder extracted before it was added has the other templates only, so it is extracted here once (as mods\stage\build.ps1
# -ExtractOnly and the launcher do for a new one).
function Confirm-ReliefTemplate([string]$StageLegacy, [string]$Retoc, [string]$Paks, [string]$Key = 'relief_mic_template') {
    $rel = Get-ReliefTemplate (Split-Path $PSScriptRoot) $Key
    if (Test-Path (Join-Path $StageLegacy "$rel.uexp")) { return }
    Assert-VanillaPaks $Paks
    # Out-Host: retoc's output kept off the success stream, or it joins the caller's return value (Build-PortedStage's
    # mod folder became an array and retoc to-zen got an extra argument)
    & $Retoc to-legacy --version UE5_6 --no-shaders --filter (Split-Path $rel -Leaf) $Paks $StageLegacy 2>&1 | Out-Host
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path (Join-Path $StageLegacy "$rel.uexp"))) { throw "could not extract $rel into $StageLegacy" }
}

# The road looks of config/visuals.toml drawn in soils of the game (soil_texture_1 in their [textured.<style>]: RoadSoil.cs)
function Get-SoilStyles([string]$Root) {
    $style = $null
    foreach ($line in Get-Content (Join-Path $Root 'config\visuals.toml')) {
        if ($line -match '^\s*\[') { $style = if ($line -match '^\s*\[textured\.(\w+)\]') { $Matches[1] } }
        elseif ($style -and $line -match '^\s*soil_texture_1\s*=') { $style }
    }
}

# The config stage-build reads for a spec's NativeGround: config/native-ground.toml plus [stage] (its values over
# [native_ground]); $null when the spec has none or it is not enabled.
function New-NativeGroundConfig($Spec, [string]$Root, [string]$Work, [string]$IdLower) {
    $ng = $Spec.NativeGround
    if (-not $ng -or -not $ng.Enabled) { return $null }
    $inv = [Globalization.CultureInfo]::InvariantCulture
    function Val($v) {
        if ($v -is [string]) { return '"' + $v + '"' }
        if ($v -is [bool]) { return $(if ($v) { 'true' } else { 'false' }) }
        return ([double]$v).ToString($inv)
    }
    $lines = @('', '[stage]')
    foreach ($p in $ng.PSObject.Properties | Where-Object Name -ne 'Enabled') {
        $v = $p.Value
        $lines += if ($v -is [System.Collections.IEnumerable] -and $v -isnot [string]) { "$($p.Name) = [$((@($v) | ForEach-Object { Val $_ }) -join ', ')]" } else { "$($p.Name) = $(Val $v)" }
    }
    $file = Join-Path $Work "native-ground-$IdLower.toml"
    $base = (Get-Content (Join-Path $Root 'config\native-ground.toml') -Raw).TrimEnd()
    Set-Content -Path $file -Encoding utf8 -Value ($base + "`n" + ($lines -join "`n") + "`n")
    return $file
}
