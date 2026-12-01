$ErrorActionPreference = 'Stop'
$projectPath = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$runtimePath = 'C:\Users\Manig\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
$logPath = Join-Path $projectPath 'corpus\logs\all-levels'
New-Item -ItemType Directory -Path $logPath -Force | Out-Null
$env:PYTHONUTF8 = '1'
$env:PYTHONUNBUFFERED = '1'
$runStamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$supervisorProcess = Start-Process -FilePath $runtimePath -ArgumentList @('-u', 'tools/run_full_corpus_build.py') -WorkingDirectory $projectPath -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logPath "supervisor-$runStamp.out.log") -RedirectStandardError (Join-Path $logPath "supervisor-$runStamp.err.log") -PassThru
Write-Output ('Full corpus supervisor PID: ' + $supervisorProcess.Id)
