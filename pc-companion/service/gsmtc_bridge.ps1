$ErrorActionPreference = 'SilentlyContinue'
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

Add-Type -AssemblyName System.Runtime.WindowsRuntime | Out-Null

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

$asStreamMethod = ([System.IO.WindowsRuntimeStreamExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsStreamForRead' -and $_.GetParameters().Count -eq 1
})[0]

Function Await-WinRT($WinRtTask, $ResultType) {
    if ($null -eq $WinRtTask) { return $null }
    try {
        $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
        $netTask = $asTask.Invoke($null, @($WinRtTask))
        $completed = $netTask.Wait(2200)
        if ($completed -and $netTask.Status -eq 'RanToCompletion') {
            return $netTask.Result
        }
    } catch {}
    return $null
}

[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.IRandomAccessStreamWithContentType,Windows.Storage.Streams,ContentType=WindowsRuntime] | Out-Null

$mgr = Await-WinRT ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
$thumbCache = @{}

Function Get-SessionsSnapshot($includeThumbs) {
    if ($null -eq $mgr) {
        return @{ ok = $false; sessions = @(); error = "GSMTC Manager unavailable" }
    }
    $cur = $mgr.GetCurrentSession()
    $curId = if ($null -ne $cur) { [string]$cur.SourceAppUserModelId } else { "" }
    $rawSessions = $mgr.GetSessions()
    $outList = New-Object System.Collections.ArrayList

    foreach ($s in $rawSessions) {
        try {
            $sid = [string]$s.SourceAppUserModelId
            $info = $s.GetPlaybackInfo()
            $tl = $s.GetTimelineProperties()
            $props = Await-WinRT ($s.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])

            $statusStr = if ($null -ne $info) { $info.PlaybackStatus.ToString() } else { "Stopped" }
            $titleStr = if ($null -ne $props -and $null -ne $props.Title) { [string]$props.Title } else { "" }
            $artistStr = if ($null -ne $props -and $null -ne $props.Artist) { [string]$props.Artist } else { "" }
            $albumStr = if ($null -ne $props -and $null -ne $props.AlbumTitle) { [string]$props.AlbumTitle } else { "" }

            $posSec = 0.0
            $durSec = 0.0
            if ($null -ne $tl) {
                $posSec = [double]$tl.Position.TotalSeconds
                $durSec = [double]$tl.EndTime.TotalSeconds
                if ($statusStr -eq 'Playing' -and $tl.LastUpdatedTime.Year -gt 2000) {
                    $elapsed = ([DateTimeOffset]::UtcNow - $tl.LastUpdatedTime).TotalSeconds
                    if ($elapsed -gt 0 -and $elapsed -lt 7200) {
                        $posSec = $posSec + $elapsed
                    }
                }
                if ($durSec -gt 0 -and $posSec -gt $durSec) {
                    $posSec = $durSec
                }
                if ($posSec -lt 0) { $posSec = 0.0 }
            }

            $cacheKey = "$sid|$titleStr|$artistStr"
            $thumbB64 = ""
            if ($includeThumbs -and $titleStr.Length -gt 0) {
                if ($thumbCache.ContainsKey($cacheKey)) {
                    $thumbB64 = $thumbCache[$cacheKey]
                } elseif ($null -ne $props -and $null -ne $props.Thumbnail) {
                    try {
                        $rtStream = Await-WinRT ($props.Thumbnail.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
                        if ($null -ne $rtStream) {
                            $netStream = $asStreamMethod.Invoke($null, @($rtStream))
                            $ms = New-Object System.IO.MemoryStream
                            $netStream.CopyTo($ms)
                            $bytes = $ms.ToArray()
                            if ($bytes.Length -gt 64) {
                                $thumbB64 = "data:image/jpeg;base64," + [Convert]::ToBase64String($bytes)
                                if ($thumbCache.Count -gt 25) { $thumbCache.Clear() }
                                $thumbCache[$cacheKey] = $thumbB64
                            }
                            $ms.Dispose()
                            $netStream.Dispose()
                        }
                    } catch {}
                }
            }

            $ctrl = if ($null -ne $info) { $info.Controls } else { $null }
            $canPlay = if ($null -ne $ctrl) { [bool]$ctrl.IsPlayEnabled } else { $true }
            $canPause = if ($null -ne $ctrl) { [bool]$ctrl.IsPauseEnabled } else { $true }
            $canPlayPause = if ($null -ne $ctrl) { [bool]($ctrl.IsPlayPauseToggleEnabled -or $ctrl.IsPlayEnabled -or $ctrl.IsPauseEnabled) } else { $true }
            $canNext = if ($null -ne $ctrl) { [bool]$ctrl.IsNextEnabled } else { $false }
            $canPrev = if ($null -ne $ctrl) { [bool]$ctrl.IsPreviousEnabled } else { $false }
            $canStop = if ($null -ne $ctrl) { [bool]$ctrl.IsStopEnabled } else { $false }
            $canSeek = if ($null -ne $ctrl) { [bool]($ctrl.IsPlaybackPositionEnabled -and $durSec -gt 0) } else { $false }

            [void]$outList.Add(@{
                session_id = $sid
                is_current = [bool]($sid -eq $curId)
                playback_status = $statusStr
                title = $titleStr
                artist = $artistStr
                album = $albumStr
                position_seconds = [math]::Round($posSec, 1)
                duration_seconds = [math]::Round($durSec, 1)
                artwork_base64 = $thumbB64
                capabilities = @{
                    can_play = $canPlay
                    can_pause = $canPause
                    can_play_pause = $canPlayPause
                    can_next = $canNext
                    can_previous = $canPrev
                    can_stop = $canStop
                    can_seek = $canSeek
                    provider = "Windows GSMTC"
                }
            })
        } catch {}
    }

    return @{
        ok = $true
        current_session_id = $curId
        sessions = $outList
    }
}

Function Invoke-SessionCommand($req) {
    if ($null -eq $mgr) {
        return @{ ok = $false; error = "GSMTC Manager unavailable" }
    }
    $targetSid = [string]$req.session_id
    $action = ([string]$req.action).ToLower()
    $target = $null

    $rawSessions = $mgr.GetSessions()
    if ($targetSid.Length -gt 0) {
        foreach ($s in $rawSessions) {
            if ([string]$s.SourceAppUserModelId -eq $targetSid -or ([string]$s.SourceAppUserModelId).ToLower().Contains($targetSid.ToLower())) {
                $target = $s
                break
            }
        }
    }
    if ($null -eq $target) {
        $target = $mgr.GetCurrentSession()
    }
    if ($null -eq $target -and $rawSessions.Count -gt 0) {
        $target = $rawSessions[0]
    }
    if ($null -eq $target) {
        return @{ ok = $false; error = "No active GSMTC media session found" }
    }

    $executed = $false
    switch ($action) {
        "play" {
            $executed = [bool](Await-WinRT ($target.TryPlayAsync()) ([bool]))
        }
        "pause" {
            $executed = [bool](Await-WinRT ($target.TryPauseAsync()) ([bool]))
        }
        "play_pause" {
            $executed = [bool](Await-WinRT ($target.TryTogglePlayPauseAsync()) ([bool]))
            if (-not $executed) {
                $st = $target.GetPlaybackInfo().PlaybackStatus.ToString()
                if ($st -eq "Playing") {
                    $executed = [bool](Await-WinRT ($target.TryPauseAsync()) ([bool]))
                } else {
                    $executed = [bool](Await-WinRT ($target.TryPlayAsync()) ([bool]))
                }
            }
        }
        "next" {
            $executed = [bool](Await-WinRT ($target.TrySkipNextAsync()) ([bool]))
        }
        "previous" {
            $executed = [bool](Await-WinRT ($target.TrySkipPreviousAsync()) ([bool]))
        }
        "prev" {
            $executed = [bool](Await-WinRT ($target.TrySkipPreviousAsync()) ([bool]))
        }
        "stop" {
            $executed = [bool](Await-WinRT ($target.TryStopAsync()) ([bool]))
        }
        "seek" {
            $posSec = [double]$req.position_seconds
            if ($posSec -lt 0) { $posSec = 0.0 }
            $ticks = [int64]($posSec * 10000000.0)
            $executed = [bool](Await-WinRT ($target.TryChangePlaybackPositionAsync($ticks)) ([bool]))
        }
    }

    return @{
        ok = $executed
        action = $action
        session_id = [string]$target.SourceAppUserModelId
    }
}

while ($null -ne ($line = [Console]::In.ReadLine())) {
    $line = $line.Trim()
    if ($line.Length -eq 0) { continue }
    if ($line -eq "EXIT") { break }
    try {
        $req = $line | ConvertFrom-Json
        $cmd = ([string]$req.cmd).ToLower()
        if ($cmd -eq "control") {
            $res = Invoke-SessionCommand $req
        } else {
            $incThumb = if ($null -ne $req.include_thumbnails) { [bool]$req.include_thumbnails } else { $true }
            $res = Get-SessionsSnapshot $incThumb
        }
        $jsonOut = ConvertTo-Json -InputObject $res -Compress -Depth 6
        [Console]::Out.WriteLine($jsonOut)
        [Console]::Out.Flush()
    } catch {
        $errJson = ConvertTo-Json -InputObject @{ ok = $false; error = $_.Exception.Message } -Compress
        [Console]::Out.WriteLine($errJson)
        [Console]::Out.Flush()
    }
}
