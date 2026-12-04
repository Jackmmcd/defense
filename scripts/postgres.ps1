<#
  Portable PostgreSQL for local development (no Docker, no Windows service).

  .\scripts\postgres.ps1 install   # download official EDB binaries into .postgres\pgsql (~330 MB zip)
  .\scripts\postgres.ps1 init      # create cluster + databases (trust auth, localhost only, port 5433)
  .\scripts\postgres.ps1 start
  .\scripts\postgres.ps1 stop
  .\scripts\postgres.ps1 status

  Removing the .postgres folder removes everything.
#>
param([Parameter(Mandatory = $true)][ValidateSet('install', 'init', 'start', 'stop', 'status')] [string]$Action,
      [string]$Version = '18.1-1', [int]$Port = 5433)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$PgRoot = Join-Path $Root '.postgres'
$Bin = Join-Path $PgRoot 'pgsql\bin'
$Data = Join-Path $PgRoot 'data'
$Log = Join-Path $PgRoot 'server.log'

switch ($Action) {
  'install' {
    New-Item -ItemType Directory -Force $PgRoot | Out-Null
    $zip = Join-Path $PgRoot 'pg.zip'
    $url = "https://get.enterprisedb.com/postgresql/postgresql-$Version-windows-x64-binaries.zip"
    Write-Host "Downloading $url"
    Invoke-WebRequest -Uri $url -OutFile $zip
    Expand-Archive -Path $zip -DestinationPath $PgRoot -Force
    Remove-Item $zip -Confirm:$false
    Remove-Item -Recurse -Force (Join-Path $PgRoot 'pgsql\pgAdmin 4'), (Join-Path $PgRoot 'pgsql\doc') -ErrorAction SilentlyContinue
    Write-Host "Installed to $Bin"
  }
  'init' {
    & "$Bin\initdb.exe" -D $Data -U dpi -A trust -E UTF8 --locale=C
    & "$Bin\pg_ctl.exe" -D $Data -o "-p $Port -c listen_addresses=localhost" -l $Log start -w
    foreach ($db in 'defense_procurement', 'defense_procurement_test', 'defense_procurement_demo') {
      & "$Bin\createdb.exe" -h localhost -p $Port -U dpi $db
    }
  }
  'start' { & "$Bin\pg_ctl.exe" -D $Data -o "-p $Port -c listen_addresses=localhost" -l $Log start -w }
  'stop' { & "$Bin\pg_ctl.exe" -D $Data stop -m fast }
  'status' { & "$Bin\pg_ctl.exe" -D $Data status }
}
