$root=Split-Path -Parent $MyInvocation.MyCommand.Path
$state=Join-Path $root '.wrangler\movie-scan-process.json'
if(!(Test-Path $state)){Write-Output 'no scan state';return}
$x=Get-Content -Raw $state | ConvertFrom-Json
$p=Get-Process -Id $x.pid -ErrorAction Stop
if($p.ProcessName -notmatch '^python(w)?([0-9.]+)?$' -or $p.StartTime.ToUniversalTime().Ticks.ToString() -ne $x.created){
    throw 'Process identity does not match. No action taken.'
}
Stop-Process -InputObject $p -ErrorAction Stop
$p.WaitForExit()
Remove-Item -LiteralPath $state
Remove-Item -LiteralPath (Join-Path $root '.wrangler/v22/movie-update.lock') -ErrorAction SilentlyContinue
Write-Output "stopped $($x.pid)"
