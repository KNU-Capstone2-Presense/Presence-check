param(
    [Parameter(Mandatory=$true)][string]$Qr,
    [Parameter(Mandatory=$true)][string]$Image,
    [int]$Students=5,
    [int]$Rounds=1,
    [double]$Stagger=0,
    [double]$Pause=2,
    [string]$Url='wss://localhost:8443/ws',
    [string]$Ca,
    [ValidateSet('direct','relay')][string]$Label='direct'
)
$ErrorActionPreference='Stop'
$qrPath=(Resolve-Path -LiteralPath $Qr).Path
$imagePath=(Resolve-Path -LiteralPath $Image).Path
if($Ca){$Ca=(Resolve-Path -LiteralPath $Ca).Path}
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$loadArgs=@('load-test/load_test.py','--qr',$qrPath,'--image',$imagePath,'--students',$Students,'--rounds',$Rounds,'--stagger',$Stagger,'--pause',$Pause,'--url',$Url,'--label',$Label)
if($Ca){$loadArgs+=@('--ca',$Ca)}elseif($Url -eq 'wss://localhost:8443/ws'){$loadArgs+=@('--ca','certs/ca.pem')}
& .\.venv\Scripts\python.exe @loadArgs
if($LASTEXITCODE -ne 0){throw 'Load test failed. Check the output above.'}
