# Requiere: Python 3, git y permiso temporal para ejecutar scripts PowerShell.
# Uso recomendado:
# Set-ExecutionPolicy -ExecutionPolicy Bypass -Scope Process
# .\start.ps1

$ErrorActionPreference = "Stop"

$scriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = Split-Path -Parent $scriptRoot
$envPath = Join-Path $projectRoot ".env"
$rootCAPath = Join-Path $scriptRoot "AmazonRootCA1.pem"
$certPath = Join-Path $scriptRoot "certificate.pem.crt"
$keyPath = Join-Path $scriptRoot "private.pem.key"
$sdkPath = Join-Path $scriptRoot "aws-iot-device-sdk-python-v2"
$samplePath = Join-Path $sdkPath "samples\mqtt\mqtt5_x509.py"
$clientId = "mineria-sensor-publisher"
$topic = "mina/diagnostico/prueba"

function Test-Python3 {
    param(
        [string]$PythonExecutable
    )

    try {
        $ver = & $PythonExecutable -c "import sys; print(sys.version_info[0])" 2>&1
        return $ver -eq 3
    } catch {
        return $false
    }
}

function Get-EnvValue {
    param(
        [string]$Key,
        [string]$FilePath
    )

    if (!(Test-Path $FilePath)) {
        throw "No se encontro el archivo .env en $FilePath"
    }

    $line = Get-Content $FilePath | Where-Object { $_ -match "^$Key=" } | Select-Object -First 1
    if (!$line) {
        throw "No se encontro la variable $Key en $FilePath"
    }

    return ($line -split "=", 2)[1].Trim()
}

$python3 = "python3.exe"
if (!(Test-Python3 -PythonExecutable $python3)) {
    $python3 = "python.exe"
    if (!(Test-Python3 -PythonExecutable $python3)) {
        throw "Python 3 debe estar disponible como python3.exe o python.exe"
    }
}

$awsEndpoint = Get-EnvValue -Key "AWS_IOT_ENDPOINT" -FilePath $envPath
if ([string]::IsNullOrWhiteSpace($awsEndpoint) -or $awsEndpoint.StartsWith("xxxxxxxx")) {
    throw "AWS_IOT_ENDPOINT no esta configurado correctamente en $envPath"
}

Write-Host ""
Write-Host "Usando Python 3 via: $python3"
Write-Host "Usando endpoint AWS IoT Core: $awsEndpoint"
Write-Host "Usando client ID de prueba: $clientId"
Write-Host "Usando topic de prueba: $topic"

if (!(Test-Path $rootCAPath)) {
    Write-Host ""
    Write-Host "Descargando AmazonRootCA1.pem..."
    Invoke-WebRequest -Uri "https://www.amazontrust.com/repository/AmazonRootCA1.pem" -OutFile $rootCAPath
}

if (!(Test-Path $certPath)) {
    throw "No se encontro el certificado del dispositivo: $certPath"
}

if (!(Test-Path $keyPath)) {
    throw "No se encontro la clave privada del dispositivo: $keyPath"
}

if (!(Test-Path $sdkPath)) {
    Write-Host ""
    Write-Host "Clonando AWS IoT Device SDK for Python v2..."
    git clone https://github.com/aws/aws-iot-device-sdk-python-v2 --recursive $sdkPath
}

& $python3 -c "import awsiot" *> $null
if (!$?) {
    Write-Host ""
    Write-Host "Instalando AWS IoT Device SDK..."
    & $python3 -m pip install $sdkPath
    if (!$?) {
        throw "No fue posible instalar AWS IoT Device SDK for Python v2"
    }
}

if (!(Test-Path $samplePath)) {
    throw "No se encontro el sample mqtt5_x509.py en $samplePath"
}

Write-Host ""
Write-Host "Ejecutando sample MQTT5 con certificados X.509..."
& $python3 $samplePath --endpoint $awsEndpoint --cert $certPath --key $keyPath --client_id $clientId --topic $topic --count 5