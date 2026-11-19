<# Team GitHub helper launcher. Requires Python 3.10+ and Git. #>
[CmdletBinding()]
param([string]$Path)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$helper = Join-Path $PSScriptRoot 'github_helper.py'
$python = $null
$prefix = @()
foreach ($candidate in @('py', 'python3', 'python')) {
    if (Get-Command $candidate -ErrorAction SilentlyContinue) {
        $arguments = @()
        if ($candidate -eq 'py') { $arguments = @('-3') }
        try {
            & $candidate @arguments -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>$null
            if ($LASTEXITCODE -eq 0) { $python = $candidate; $prefix = $arguments; break }
        } catch { }
    }
}
if (-not $python) {
    Write-Host 'Python 3.10+ is required. Install Python, then reopen this launcher.'
    exit 1
}
$arguments = @($prefix) + @($helper)
if ($Path) { $arguments += @('--path', $Path) }
& $python @arguments
exit $LASTEXITCODE
