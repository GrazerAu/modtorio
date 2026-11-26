<# Start this agent session's visible Blender MCP session on its own port when none is running.
   Never rebuild model source. #>
[CmdletBinding()]
param(
    [string] $Python = '',
    [ValidateRange(1, 60)] [int] $TimeoutSeconds = 40
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$system = if ($env:FORGE_PYTHON) { $env:FORGE_PYTHON } else { 'python' }
$blender = & $system -c "import sys; sys.path.insert(0, sys.argv[1]); from forge.gates import blender; print(blender())" $root
if (-not (Test-Path $blender)) { throw "Blender not found at $blender" }
if (-not $Python) {
    $version = (Split-Path -Leaf (Split-Path -Parent $blender)) -replace '^Blender ', ''
    $Python = Join-Path (Split-Path -Parent $blender) "$version\python\bin\python.exe"
}
$Python = (Get-Command $Python -ErrorAction Stop).Source
# This session's port (forge.session). Every check below and the Blender this starts use it.
$port = & $Python (Join-Path $PSScriptRoot 'mcp.py') port
if ($LASTEXITCODE -ne 0 -or "$port" -notmatch '^\d+$') {
    throw 'No Blender MCP port for this session. The message above names the cause.'
}
$port = [int]$port
$env:FORGE_MCP_PORT = "$port"
function Test-McpReady {
    # Windows PowerShell treats native stderr as an error under Stop.
    $savedPreference = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    & $Python (Join-Path $PSScriptRoot 'mcp.py') ping 2>$null | Out-Null
    $ok = $LASTEXITCODE -eq 0
    $ErrorActionPreference = $savedPreference
    return $ok
}
function Get-VisibleBlender {
    @(Get-Process blender -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 })
}
function Get-VisibleMcpBlender {
    $listeners = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
    foreach ($entry in $listeners) {
        $owner = Get-Process -Id $entry.OwningProcess -ErrorAction SilentlyContinue
        if ($owner -and $owner.ProcessName -eq 'blender' -and $owner.MainWindowHandle -ne 0) {
            $owner
        }
    }
}
$mutex = [Threading.Mutex]::new($false, "Local\ForgeBlenderMcpStartup-$port")
$locked = $false
try {
    try { $locked = $mutex.WaitOne(10000) }
    catch [Threading.AbandonedMutexException] { $locked = $true }
    if (-not $locked) { throw 'Another Forge launcher is starting Blender; retry shortly.' }
    if (Test-McpReady) {
        if (-not @(Get-VisibleMcpBlender).Count) {
            throw 'Blender MCP is responsive, but no visible Blender window was found. Close the hidden session and start a visible GUI.'
        }
        Write-Host "[gui] MCP responsive on port $port; reusing visible session"
    } else {
        $listener = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
        if ($listener.Count -and -not @(Get-VisibleMcpBlender).Count) {
            throw "Port $port is occupied without a visible Blender window. Close that session before starting a visible GUI."
        }
        # A session port belongs to this session alone, so only a Blender on it stops a launch. On
        # the shared default port an open Blender without the add-on does too, so no duplicate starts.
        $running = if ($port -eq 9876) { @(Get-VisibleBlender) } else { @(Get-VisibleMcpBlender) }
        if (-not $running.Count) {
            if (-not (Test-Path -LiteralPath $blender)) { throw "Blender not found at $blender" }
            $boot = Join-Path $env:TEMP ('forge_mcp_boot_' + [guid]::NewGuid().ToString('N') + '.py')
            $rootLiteral = ConvertTo-Json $root -Compress
            @"
import sys, bpy, addon_utils, os
sys.path.insert(0, $rootLiteral)
# The Blender Lab MCP extension starts its server itself once enabled. Its register() reads its own
# preferences, which exist only when the add-on is in this session's preferences (default_set);
# without them it raises before scheduling the autostart. Auto-save is off, so nothing persists.
# The autostart timer reads the port after this script ends, so it binds this session's port.
bpy.context.preferences.use_preferences_save = False
addon_utils.enable('bl_ext.user_default.mcp', default_set=True, persistent=False)
bpy.context.preferences.addons['bl_ext.user_default.mcp'].preferences.port = $port
bpy.context.scene['_forge_live_owned'] = True
# Close this Blender once it is idle and leave a heartbeat (forge/bl/gui_idle.py).
try:
    from forge.bl import gui_idle
    gui_idle.install($port)
except Exception as exc:
    print(f'[forge] GUI idle: WARNING not started ({exc})', file=sys.stderr)
# Factory startup selects no Cycles device, so a Rendered viewport would run on every CPU core.
try:
    from forge.bl import rig
    rig.gui_device()
except Exception as exc:
    print(f'[forge] GUI Cycles device: WARNING not set ({exc})', file=sys.stderr)
os.unlink(__file__)
"@ | Set-Content -LiteralPath $boot -Encoding UTF8
            Write-Host "[gui] launching Blender on port $port"
            Start-Process -FilePath $blender -ArgumentList @('--factory-startup', '--online-mode', '-P', ('"' + $boot + '"')) | Out-Null
        }
        $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
        $ready = $false
        while ([DateTime]::UtcNow -lt $deadline) {
            if (Test-McpReady) { $ready = $true; break }
            Start-Sleep -Milliseconds 500
        }
        if (-not $ready) {
            throw "Blender MCP did not answer on port $port within the readiness limit, and no duplicate was launched. A Blender already open on this port that shows Not Responding is busy or hung: wait for it, or close it and retry (forge scene reap ends one hung for an hour). Otherwise enable the Blender Lab MCP add-on in the open Blender."
        }
        if (-not @(Get-VisibleMcpBlender).Count) {
            throw 'Blender MCP started, but no visible Blender window was found.'
        }
        Write-Host "[gui] MCP responsive in visible Blender on port $port"
    }
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
