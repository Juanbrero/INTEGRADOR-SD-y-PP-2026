param(
    [Parameter(Mandatory, ParameterSetName='GKE')] [string]$SecretsDirectory,
    [Parameter(Mandatory, ParameterSetName='Compose')] [switch]$Local,
    [Parameter(ParameterSetName='GKE')] [switch]$InferHive,
    [ValidateRange(1, 65535)] [int]$LocalPort = 15671,
    [string]$Python = '.venv\Scripts\python.exe',
    [string]$CudaBinary = 'bin\hit7_cuda.exe'
)

$ErrorActionPreference = 'Stop'
$repo = Join-Path $PSScriptRoot '..\..' -Resolve
if ($Local) {
    $InferHive = $true
    $password = Get-Content -LiteralPath (Join-Path $repo '.env.local') |
        Where-Object { $_ -match '^RABBITMQ_PASSWORD=[a-zA-Z0-9_-]+$' } |
        Select-Object -First 1
    if (-not $password) { throw 'Falta RABBITMQ_PASSWORD en .env.local con el formato del README.' }
    $workerEnv = @{ RABBITMQ_URL = "amqp://stickerchain:$($password.Split('=')[1])@127.0.0.1:15673" }
} else {
    $urlFile = Join-Path $SecretsDirectory 'gpu-broker-url'
    $caFile = (Get-Item -LiteralPath (Join-Path $SecretsDirectory 'broker-ca.crt')).FullName
    $remoteUri = $null
    $brokerUrl = (Get-Content -LiteralPath $urlFile -Raw).Trim()
    if (-not [uri]::TryCreate($brokerUrl, [UriKind]::Absolute, [ref]$remoteUri) -or
        $remoteUri.Scheme -ne 'amqps' -or $remoteUri.HostNameType -ne [UriHostNameType]::Dns -or
        -not $remoteUri.UserInfo.Contains(':')) {
        throw 'El archivo gpu-broker-url debe contener una URL AMQPS con usuario, contraseña y nombre DNS.'
    }

    $localUri = [UriBuilder]::new($remoteUri)
    $localUri.Host = '127.0.0.1'
    $localUri.Port = $LocalPort
    $workerEnv = @{
        RABBITMQ_URL = $localUri.Uri.AbsoluteUri
        RABBITMQ_CA_FILE = $caFile
        RABBITMQ_TLS_SERVER_NAME = $remoteUri.DnsSafeHost
    }
}

Push-Location -LiteralPath $repo
try {
    $pythonPath = (Get-Item -LiteralPath $Python).FullName
    if ($InferHive) {
        $workerArgs = @('-m', 'Pilar3.inferhive_client')
    } else {
        $workerEnv.CUDA_BINARY = (Get-Item -LiteralPath $CudaBinary).FullName
        $workerEnv.MINER_ID = 'stickerchain-gpu-pc'
        $workerArgs = @('Pilar3/worker_miner.py')
    }
    $previous = @{}
    foreach ($name in $workerEnv.Keys) {
        $previous[$name] = [Environment]::GetEnvironmentVariable($name)
        [Environment]::SetEnvironmentVariable($name, $workerEnv[$name])
    }
    try {
        & $pythonPath -u @workerArgs
        if ($LASTEXITCODE -ne 0) { throw "El minero terminó con código $LASTEXITCODE." }
    } finally {
        foreach ($name in $previous.Keys) {
            [Environment]::SetEnvironmentVariable($name, $previous[$name])
        }
    }
} finally {
    Pop-Location
}
