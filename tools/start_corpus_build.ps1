$ErrorActionPreference = 'Stop'
$projectPath = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$runtimePath = 'C:\Users\Manig\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
$logPath = Join-Path $projectPath 'corpus\logs'
New-Item -ItemType Directory -Path $logPath -Force | Out-Null
$env:PYTHONUTF8 = '1'
$env:PYTHONUNBUFFERED = '1'
$supervisorProcess = Start-Process -FilePath $runtimePath -ArgumentList @('-u', 'tools/run_corpus_build.py') -WorkingDirectory $projectPath -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logPath 'supervisor.out.log') -RedirectStandardError (Join-Path $logPath 'supervisor.err.log') -PassThru
Write-Output ('Corpus supervisor PID: ' + $supervisorProcess.Id)
