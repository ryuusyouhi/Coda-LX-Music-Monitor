$state=Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) '.wrangler\movie-scan-process.json'
if(Test-Path $state){$x=Get-Content $state|ConvertFrom-Json; $p=Get-Process -Id $x.pid -ErrorAction SilentlyContinue; [pscustomobject]@{pid=$x.pid;mode=$x.mode;running=[bool]$p;log=$x.log}}else{'no scan state'}
