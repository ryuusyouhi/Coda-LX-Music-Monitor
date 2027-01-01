param([ValidateSet('full','daily','debug')][string]$Mode='daily')
$root=Split-Path -Parent $MyInvocation.MyCommand.Path
$state=Join-Path $root '.wrangler\movie-scan-process.json'
if(Test-Path $state){$old=Get-Content $state|ConvertFrom-Json; if(Get-Process -Id $old.pid -ErrorAction SilentlyContinue){throw "movie scan already running: $($old.pid)"}}
$python=(Get-Command python -ErrorAction Stop).Source
$log=Join-Path $root ('.wrangler\movie-scan-'+(Get-Date -Format 'yyyyMMdd-HHmmss')+'.log')
$err=Join-Path $root ('.wrangler\movie-scan-'+(Get-Date -Format 'yyyyMMdd-HHmmss')+'.err.log')
& $python -B (Join-Path $root 'scripts/catalog_snapshot.py')
if($LASTEXITCODE -ne 0){ throw 'Snapshot verification failed' }
$p=Start-Process -FilePath $python -ArgumentList @('-u','scripts/update_movies.py','--mode',$Mode) -WorkingDirectory $root -RedirectStandardOutput $log -RedirectStandardError $err -PassThru -WindowStyle Hidden
@{pid=$p.Id;created=$p.StartTime.ToUniversalTime().Ticks.ToString();mode=$Mode;started=(Get-Date).ToString('o');log=$log}|ConvertTo-Json|Set-Content $state
Write-Output "started pid=$($p.Id)"
