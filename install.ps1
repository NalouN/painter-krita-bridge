# Installe Krita Bridge dans Substance 3D Painter et Krita.
#
# Deux modes :
#   - copie (defaut pour un zip telecharge) : les plugins sont copies, le dossier telecharge peut etre supprime.
#     Relancer le script pour mettre a jour.
#   - lien (-Link, defaut dans un clone git) : les dossiers sont lies (junctions) ; une modification du code
#     est prise en compte au prochain redemarrage des logiciels, sans reinstaller.
param(
    [switch]$Link,
    [switch]$Copy
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$marker = '.installed_by_krita_bridge'

if (-not $Link -and -not $Copy) { $Link = Test-Path (Join-Path $root '.git') }
$mode = if ($Link) { 'lien' } else { 'copie' }

$painterPlugins = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Adobe\Adobe Substance 3D Painter\python\plugins'
$kritaPlugins = Join-Path $env:APPDATA 'krita\pykrita'

function Remove-Previous($path) {
    if (-not (Test-Path $path)) { return }
    $item = Get-Item $path -Force
    if ($item.LinkType) { $item.Delete(); return }
    if (Test-Path (Join-Path $path $marker)) { Remove-Item $path -Recurse -Force; return }
    throw "$path existe deja et n'a pas ete installe par ce script : supprime-le a la main."
}

function Install-Folder($dest, $source) {
    Remove-Previous $dest
    if ($Link) {
        New-Item -ItemType Junction -Path $dest -Target $source | Out-Null
        Write-Host "  $dest -> $source"
    } else {
        Copy-Item $source $dest -Recurse
        Get-ChildItem $dest -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force
        New-Item -ItemType File (Join-Path $dest $marker) | Out-Null
        Write-Host "  $dest (copie)"
    }
}

Write-Host "Installation de Krita Bridge (mode $mode)"
Write-Host 'Substance 3D Painter :'
New-Item -ItemType Directory -Force $painterPlugins | Out-Null
Install-Folder (Join-Path $painterPlugins 'krita_bridge') (Join-Path $root 'painter_plugin\krita_bridge')

Write-Host 'Krita :'
New-Item -ItemType Directory -Force $kritaPlugins | Out-Null
Install-Folder (Join-Path $kritaPlugins 'krita_bridge') (Join-Path $root 'krita_plugin\krita_bridge')
Copy-Item (Join-Path $root 'krita_plugin\krita_bridge.desktop') $kritaPlugins -Force
Write-Host "  $kritaPlugins\krita_bridge.desktop"

Write-Host ''
Write-Host 'Fini. Etapes restantes :'
Write-Host '  - Painter : menu Python > cocher krita_bridge (puis Window > Views > Krita Bridge si le panneau est cache).'
Write-Host '  - Krita : Settings > Configure Krita > Python Plugin Manager > cocher "Krita Bridge", redemarrer Krita,'
Write-Host '            puis Settings > Dockers > Krita Bridge.'
