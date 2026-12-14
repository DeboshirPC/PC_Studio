$ErrorActionPreference = 'Stop'
$runtime = $env:SCULTA_PYTHON
if (-not $runtime) {
    $node = Get-Command node -ErrorAction SilentlyContinue
    if ($node) {
        $bundled = Join-Path (Split-Path $node.Source) '../../python/python.exe'
        if (Test-Path -LiteralPath $bundled) { $runtime = $bundled }
    }
}
if (-not $runtime) { $runtime = 'python' }
& $runtime -B -X utf8 (Join-Path $PSScriptRoot 'loop.py') @args
exit $LASTEXITCODE
