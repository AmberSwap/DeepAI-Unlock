[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$NodePath,
    [Parameter(Mandatory)][string]$NodeLicensePath,
    [Parameter(Mandatory)][string]$IsccPath,
    [string]$Python = 'python',
    [string]$BuildDirectory = (Join-Path $PSScriptRoot '.build'),
    [string]$OutputDirectory = (Join-Path $PSScriptRoot 'dist')
)

$ErrorActionPreference = 'Stop'
$node = (Resolve-Path -LiteralPath $NodePath).Path
$nodeLicense = (Resolve-Path -LiteralPath $NodeLicensePath).Path
$iscc = (Resolve-Path -LiteralPath $IsccPath).Path
& $node -e 'process.exit(process.arch === ''x64'' && parseInt(process.versions.node) >= 24 ? 0 : 1)'
if ($LASTEXITCODE -ne 0) { throw 'Node.js x64 version 24 or later is required.' }
& $Python -c 'import struct, tkinter; assert struct.calcsize(''P'') == 8'
if ($LASTEXITCODE -ne 0) { throw 'Python x64 with Tkinter is required.' }

$directories = New-Item -ItemType Directory -Force -Path $BuildDirectory, $OutputDirectory
$build = $directories[0].FullName
$output = $directories[1].FullName
$payload = Join-Path $build 'dist'
$pythonHome = (& $Python -c 'import sys; print(sys.base_prefix)').Trim()
& npm.cmd install --prefix $PSScriptRoot --ignore-scripts --no-audit --no-fund
if ($LASTEXITCODE -ne 0) { throw 'npm install failed.' }
$options = @(
    '--noconfirm', '--onedir', '--windowed', '--name', 'DeepAI Unlock',
    '--distpath', $payload, '--workpath', (Join-Path $build 'pyinstaller'), '--specpath', $build,
    '--add-data', ((Join-Path $PSScriptRoot 'deepai-unlock.js') + ':.'),
    '--add-data', ((Join-Path $PSScriptRoot 'bridge.js') + ':.'),
    '--copy-metadata', 'psutil',
    '--hidden-import', 'pystray._win32',
    '--copy-metadata', 'pystray',
    '--copy-metadata', 'pillow',
    '--copy-metadata', 'six',
    '--copy-metadata', 'cryptography',
    '--add-data', ((Join-Path $PSScriptRoot 'logo.png') + ':.'),
    '--add-data', ((Join-Path $PSScriptRoot 'Manrope-*.ttf') + ':.'),
    '--add-data', ((Join-Path $PSScriptRoot 'Manrope-OFL.txt') + ':licenses'),
    '--icon', (Join-Path $PSScriptRoot 'unlock.ico'),
    '--add-data', ((Join-Path $PSScriptRoot 'unlock.ico') + ':.'),
    '--add-data', ((Join-Path $PSScriptRoot 'node_modules') + ':node_modules'),
    '--add-binary', ($node + ':runtime'),
    '--add-data', ($nodeLicense + ':licenses'),
    '--add-data', ((Join-Path $pythonHome 'LICENSE.txt') + ':licenses\Python'),
    '--add-data', ((Join-Path $pythonHome 'tcl\tk8.6\license.terms') + ':licenses\Tk'),
    (Join-Path $PSScriptRoot 'deepai-unlock-gui.py')
)
& $Python -m PyInstaller @options
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }

$app = Join-Path $payload 'DeepAI Unlock'
& $iscc "/DBuildDir=$app" "/O$output" (Join-Path $PSScriptRoot 'installer.iss')
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup failed.' }