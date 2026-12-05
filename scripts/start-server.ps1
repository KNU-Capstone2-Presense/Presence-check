param([string]$LanIP)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
# Detect the server's network on every launch, never persist an old LAN address.
if($LanIP){
    $addresses=@(Get-NetIPAddress -AddressFamily IPv4 -IPAddress $LanIP -ErrorAction Stop | Where-Object { $_.AddressState -eq 'Preferred' })
}else{
    $interfaces=@(Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' -and $_.NetAdapter.HardwareInterface })
    $addresses=@(foreach($interface in $interfaces){
        Get-NetIPAddress -InterfaceIndex $interface.InterfaceIndex -AddressFamily IPv4 | Where-Object { $_.AddressState -eq 'Preferred' -and $_.IPAddress -notlike '169.254.*' }
    })
}
if($addresses.Count -ne 1){throw 'Cannot choose one LAN. Run start-server.ps1 -LanIP <current PC IPv4 address>.'}
$address=$addresses[0]
if($address.IPAddress -like '127.*' -or $address.IPAddress -like '169.254.*' -or $address.PrefixLength -eq 0){throw 'Choose a connected LAN address.'}
# Demo scope explicitly approved: allow the first two IPv4 octets (/16).
$env:ATTENDANCE_ALLOWED_NETWORKS=('{0}/16' -f $address.IPAddress)
Write-Host ('Student network: {0} (local relay allowed)' -f $env:ATTENDANCE_ALLOWED_NETWORKS)
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir server --host 0.0.0.0 --port 8443 --ssl-keyfile certs/server-key.pem --ssl-certfile certs/server.pem --no-proxy-headers --ws-max-size 8388608 --ws-per-message-deflate false
