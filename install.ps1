# Installe (ou desinstalle avec -Uninstall) Krita Bridge dans Substance 3D Painter et Krita.
# Usage normal : double-clic sur Install.bat. Messages en francais si Windows est en francais, sinon en anglais.
# Fichier en ASCII : PowerShell 5.1 lit mal l'UTF-8 sans BOM.
#
# Deux modes :
#   - copie (defaut) : les plugins sont copies, le dossier telecharge peut etre supprime ensuite.
#   - lien (-Link, defaut dans un clone git) : dossiers lies (junctions), pratique pour developper.
# Les parametres *Dir / *Key / KritaRc servent aux tests (installation dans un dossier jetable).
param(
    [switch]$Link,
    [switch]$Copy,
    [switch]$Uninstall,
    [switch]$Silent,
    [switch]$NoAppCheck,  # tests seulement
    [string]$Lang = (Get-UICulture).TwoLetterISOLanguageName,
    [string]$PainterDocsDir = (Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Adobe\Adobe Substance 3D Painter'),
    [string]$PykritaDir = (Join-Path $env:APPDATA 'krita\pykrita'),
    [string]$KritaRc = (Join-Path $env:LOCALAPPDATA 'kritarc'),
    [string]$PackagesDir = (Join-Path $env:LOCALAPPDATA 'Packages'),
    [string]$PainterKey = 'HKCU:\Software\Adobe\Adobe Substance 3D Painter\python_plugins\krita_bridge',
    [string]$SettingsKey = 'HKCU:\Software\KritaBridge\SubstancePainter'
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$marker = '.installed_by_krita_bridge'
$numpyVersion = '2.2.6'
$minPainter = 11  # comme MIN_PAINTER dans uv_paintover.py
$maxKrita = 5     # Krita 6 utilise PyQt6

if (-not $Link -and -not $Copy) { $Link = Test-Path -LiteralPath (Join-Path $root '.git') }

$painterDest = Join-Path $PainterDocsDir 'python\plugins\krita_bridge'
$kritaDest = Join-Path $PykritaDir 'krita_bridge'
$desktopDest = Join-Path $PykritaDir 'krita_bridge.desktop'

function T($en, $fr) { if ($Lang -eq 'fr') { $fr } else { $en } }
function Write-Ok($text) { Write-Host "  [OK] $text" -ForegroundColor Green }
function Write-Note($text) { Write-Host "  [!]  $text" -ForegroundColor Yellow }

# --------------------------------------------------------------------------- logiciels

function Wait-AppsClosed {
    if ($NoAppCheck) { return }
    # Krita reecrit ses reglages en se fermant, et Painter verrouille les fichiers charges.
    while ($true) {
        $names = @()
        if (Get-Process 'Adobe Substance 3D Painter' -ErrorAction SilentlyContinue) { $names += 'Substance 3D Painter' }
        if (Get-Process 'krita' -ErrorAction SilentlyContinue) { $names += 'Krita' }
        if (-not $names) { return }
        $list = $names -join (T ' and ' ' et ')
        if ($Silent) { throw (T "Close $list, then try again." "Ferme $list, puis relance.") }
        Write-Note (T "Save your work and close $list." "Enregistre ton travail et ferme $list.")
        Read-Host (T '       Press Enter when done' '       Appuie sur Entree quand c''est fait') | Out-Null
    }
}

function Get-SteamGames {
    $steam = (Get-ItemProperty 'HKCU:\Software\Valve\Steam' -ErrorAction SilentlyContinue).SteamPath
    if (-not $steam) { return @() }
    $libs = @($steam)
    $vdf = Join-Path $steam 'steamapps\libraryfolders.vdf'
    if (Test-Path -LiteralPath $vdf) {
        $libs += [regex]::Matches((Get-Content -LiteralPath $vdf -Raw), '"path"\s+"([^"]+)"') |
            ForEach-Object { $_.Groups[1].Value -replace '\\\\', '\' }
    }
    $libs | Select-Object -Unique | ForEach-Object { Join-Path $_ 'steamapps\common' } | Where-Object { Test-Path -LiteralPath $_ }
}

function Get-ShortcutTargets($pattern) {
    $shell = New-Object -ComObject WScript.Shell
    foreach ($menu in 'CommonPrograms', 'Programs') {
        $dir = [Environment]::GetFolderPath($menu)
        if (-not $dir) { continue }
        Get-ChildItem -LiteralPath $dir -Recurse -Filter '*.lnk' -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -match $pattern } | ForEach-Object { $shell.CreateShortcut($_.FullName).TargetPath }
    }
}

function Find-Krita {
    $paths = @("$env:ProgramFiles\Krita (x64)\bin\krita.exe", "$env:LOCALAPPDATA\Programs\Krita (x64)\bin\krita.exe")
    $paths += Get-ShortcutTargets '^Krita'
    foreach ($games in Get-SteamGames) { $paths += Join-Path $games 'Krita\krita\bin\krita.exe' }
    $found = @($paths | Where-Object { $_ -and $_ -match 'krita\.exe$' -and (Test-Path -LiteralPath $_) })
    # Krita 5 passe avant Krita 6, qui n'est pas gere.
    $supported = @($found | Where-Object { (Get-Version $_).Major -le $maxKrita })
    $supported + $found | Select-Object -First 1
}

function Find-PainterDir {
    $exe = 'Adobe Substance 3D Painter.exe'
    $paths = @("$env:ProgramFiles\Adobe\Adobe Substance 3D Painter\$exe")
    $paths += Get-ShortcutTargets 'Substance 3D Painter'
    foreach ($games in Get-SteamGames) {
        $paths += Get-ChildItem -LiteralPath $games -Directory -Filter 'Substance 3D Painter*' |
            Sort-Object Name -Descending | ForEach-Object { Join-Path $_.FullName $exe }
    }
    $found = $paths | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
    if ($found) { Split-Path $found }
}

function Get-Version($exe) {
    $info = (Get-Item -LiteralPath $exe).VersionInfo
    New-Object Version $info.FileMajorPart, $info.FileMinorPart
}

function Test-StoreKrita {
    # La version du Microsoft Store range ses reglages et ses plugins dans son propre dossier.
    [bool](Get-ChildItem -LiteralPath $PackagesDir -Directory -Filter '49800Krita_*' -ErrorAction SilentlyContinue)
}

# Previent si une version ne convient pas. Renvoie $true si le plugin ne peut pas marcher avec elle.
function Test-Versions($painterDir, $krita) {
    $blocked = $false
    # Version 0.0 : illisible, ne rien affirmer.
    if ($painterDir) {
        $version = Get-Version (Join-Path $painterDir 'Adobe Substance 3D Painter.exe')
        if ($version.Major -gt 0 -and $version.Major -lt $minPainter) {
            $blocked = $true
            Write-Note (T "Substance 3D Painter $version is too old: this plugin needs version $minPainter or later (tested on 12.2)." `
                "Substance 3D Painter $version est trop ancien : ce plugin a besoin de la version $minPainter ou plus (teste sur 12.2).")
        }
    }
    if ($krita) {
        $version = Get-Version $krita
        if ($version.Major -gt $maxKrita) {
            $blocked = $true
            Write-Note (T "Krita $version is not supported yet: install Krita 5.3 from krita.org." `
                "Krita $version n'est pas encore gere : installe Krita 5.3 depuis krita.org.")
        } elseif ($version.Major -gt 0 -and $version -lt [Version]'5.3') {
            Write-Note (T "Krita $version is untested: update to Krita 5.3 if something does not work." `
                "Krita $version n'a pas ete teste : passe a Krita 5.3 si quelque chose ne marche pas.")
        }
    } elseif (Test-StoreKrita) {
        $blocked = $true
        Write-Note (T 'Krita from the Microsoft Store is not supported: it keeps its settings elsewhere. Install the free version from krita.org, then run this again.' `
            'Le Krita du Microsoft Store n''est pas gere : il range ses reglages ailleurs. Installe la version gratuite de krita.org, puis relance.')
    }
    return $blocked
}

# --------------------------------------------------------------------------- fichiers

function Remove-Previous($path) {
    if (-not (Test-Path -LiteralPath $path)) { return }
    $item = Get-Item -LiteralPath $path -Force
    if ($item.LinkType) { $item.Delete(); return }  # le lien seulement, jamais sa cible
    if (Test-Path -LiteralPath (Join-Path $path $marker)) { Remove-Item -LiteralPath $path -Recurse -Force; return }
    throw (T "This folder already exists and was not created by this installer. Move or delete it, then try again: $path" `
        "Ce dossier existe deja et n'a pas ete installe par ce programme. Deplace-le ou supprime-le, puis relance : $path")
}

function Install-Folder($dest, $source) {
    New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
    Remove-Previous $dest
    if ($Link) {
        New-Item -ItemType Junction -Path $dest -Target $source | Out-Null
        return
    }
    New-Item -ItemType Directory $dest | Out-Null
    New-Item -ItemType File (Join-Path $dest $marker) | Out-Null  # en premier : une copie interrompue reste remplacable
    Get-ChildItem -LiteralPath $source -Force | Where-Object { $_.Name -notin '__pycache__', '_vendor' } |
        Copy-Item -Destination $dest -Recurse -Force
}

function Install-Numpy($painterDir) {
    # Python embarque par Painter : python313.dll -> cp313 (Painter 12.2).
    $tag = 'cp313'
    if ($painterDir) {
        $dll = Get-ChildItem -LiteralPath $painterDir -Filter 'python3*.dll' |
            Where-Object { $_.BaseName -match '^python3\d+$' } | Select-Object -First 1
        if ($dll) { $tag = $dll.BaseName -replace 'python', 'cp' }
    }
    $core = "numpy\_core\_multiarray_umath.$tag-win_amd64.pyd"
    $vendor = Join-Path $painterDest '_vendor'
    foreach ($dir in (Join-Path $PainterDocsDir 'python\modules'), $vendor) {
        if (Test-Path -LiteralPath (Join-Path $dir $core)) { return $true }
    }
    if (Test-Path -LiteralPath $vendor) { Remove-Item -LiteralPath $vendor -Recurse -Force }

    $wheel = Get-ChildItem -LiteralPath (Join-Path $root 'vendor'), (Join-Path $root '_vendor') -Filter "numpy-*-$tag-$tag-win_amd64.whl" -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($wheel) {
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($wheel.FullName, $vendor)  # un wheel est un zip
    } else {
        $python = if ($painterDir) { Join-Path $painterDir 'resources\pythonsdk\python.exe' }
        if (-not $python -or -not (Test-Path -LiteralPath $python)) { return $false }
        Write-Host (T '  Downloading numpy (about 13 MB)...' '  Telechargement de numpy (environ 13 Mo)...')
        $spec = if ($tag -eq 'cp313') { "numpy==$numpyVersion" } else { 'numpy>=2,<3' }
        $ErrorActionPreference = 'Continue'  # pip ecrit ses avertissements sur stderr
        & $python -m pip install $spec --target $vendor --only-binary=:all: --no-deps --quiet --disable-pip-version-check 2>&1 | Out-Null
        $ErrorActionPreference = 'Stop'
    }
    return (Test-Path -LiteralPath (Join-Path $vendor $core))
}

# --------------------------------------------------------------------------- activation

function Set-KritaPlugin([bool]$enabled) {
    # Equivaut a cocher Krita Bridge dans Python Plugin Manager. Latin-1 : relit et reecrit chaque octet a l'identique.
    $latin1 = [Text.Encoding]::GetEncoding(28591)
    $text = if (Test-Path -LiteralPath $KritaRc) { [IO.File]::ReadAllText($KritaRc, $latin1) } else { '' }
    if (-not $enabled -and -not $text) { return }
    $nl = if ($text -match "`r`n" -or -not $text) { "`r`n" } else { "`n" }
    $new = [regex]::Replace($text, '(?m)^enable_krita_bridge=.*(\r?\n|\z)', '')
    if ($enabled) {
        $section = [regex]::Match($new, '(?m)^\[python\][ \t]*\r?(\n|\z)')
        if ($section.Success) {
            $at = $section.Index + $section.Length
            $lead = if ($section.Value.EndsWith("`n")) { '' } else { $nl }
            $new = $new.Insert($at, "${lead}enable_krita_bridge=true$nl")
        } else {
            if ($new) { $new = $new.TrimEnd() + $nl + $nl }
            $new += "[python]${nl}enable_krita_bridge=true$nl"
        }
    }
    if ($new -ceq $text) { return }
    if ($text) { [IO.File]::WriteAllText("$KritaRc.krita_bridge.bak", $text, $latin1) }
    New-Item -ItemType Directory -Force (Split-Path $KritaRc) | Out-Null
    [IO.File]::WriteAllText($KritaRc, $new, $latin1)
}

function Set-RegValue($key, $name, $value) {
    if (-not (Test-Path -LiteralPath $key)) { New-Item -Path $key -Force | Out-Null }
    Set-ItemProperty -LiteralPath $key -Name $name -Value $value
}

# --------------------------------------------------------------------------- deroule

function Invoke-Install {
    foreach ($needed in 'painter_plugin\krita_bridge\__init__.py', 'krita_plugin\krita_bridge\__init__.py') {
        if (-not (Test-Path -LiteralPath (Join-Path $root $needed))) {
            throw (T 'Missing files. Extract the whole zip (right-click > Extract All), then run Install.bat again.' `
                'Fichiers manquants. Decompresse tout le zip (clic droit > Extraire tout), puis relance Install.bat.')
        }
    }
    Wait-AppsClosed
    $painterDir = Find-PainterDir
    # Le chemin deja choisi dans Painter passe avant : c'est ce Krita que Painter ouvre.
    $krita = (Get-ItemProperty -LiteralPath $SettingsKey -ErrorAction SilentlyContinue).krita_path
    if (-not $krita -or $krita -match '[\\/]WindowsApps[\\/]' -or -not (Test-Path -LiteralPath $krita) -or
        (Get-Version $krita).Major -gt $maxKrita) {
        $found = Find-Krita
        if ($found) { $krita = $found }
        elseif ($krita -match '[\\/]WindowsApps[\\/]' -or -not $krita -or -not (Test-Path -LiteralPath $krita)) { $krita = $null }
    }

    Install-Folder $painterDest (Join-Path $root 'painter_plugin\krita_bridge')
    Set-RegValue $PainterKey 'launch_at_start' 'on'  # equivaut a cocher krita_bridge dans le menu Python
    Write-Ok (T 'Painter plugin installed and enabled' 'Plugin Painter installe et active')

    Install-Folder $kritaDest (Join-Path $root 'krita_plugin\krita_bridge')
    Copy-Item -LiteralPath (Join-Path $root 'krita_plugin\krita_bridge.desktop') $desktopDest -Force
    Set-KritaPlugin $true
    Write-Ok (T 'Krita plugin installed and enabled' 'Plugin Krita installe et active')

    if (Install-Numpy $painterDir) { Write-Ok (T 'numpy ready (3D view)' 'numpy pret (vue 3D)') }
    else { Write-Note (T 'numpy not installed: UV mode works, 3D view does not. Check your connection, then run this again.' `
        'numpy non installe : le mode UV marche, pas la vue 3D. Verifie ta connexion, puis relance.') }

    if ($krita) {
        Set-RegValue $SettingsKey 'krita_path' $krita
        Write-Ok (T "Krita found: $krita" "Krita trouve : $krita")
    } else { Write-Note (T 'Krita not found. Install it (krita.org) or set the path to krita.exe in the Painter panel.' `
        'Krita introuvable. Installe-le (krita.org) ou indique krita.exe dans le panneau de Painter.') }
    if (-not $painterDir) { Write-Note (T 'Substance 3D Painter not found in its usual location. The plugin was installed anyway.' `
        'Substance 3D Painter introuvable a son emplacement habituel. Le plugin est installe quand meme.') }
    $blocked = Test-Versions $painterDir $krita

    Write-Host ''
    if ($blocked) {
        Write-Host (T 'Installed, but it will not work until you fix the point marked [!] above.' `
            'Installe, mais il ne marchera pas tant que le point marque [!] ci-dessus n''est pas regle.') -ForegroundColor Yellow
        return
    }
    Write-Host (T 'All set! Open a project in Painter: the Krita Bridge panel is there.' `
        'C''est pret ! Ouvre un projet dans Painter : le panneau Krita Bridge est la.') -ForegroundColor Cyan
    Write-Host (T '(Panel hidden? Window > Views > Krita Bridge)' '(Panneau cache ? Window > Views > Krita Bridge)')
}

function Invoke-Uninstall {
    Wait-AppsClosed
    Remove-Previous $painterDest
    Remove-Previous $kritaDest
    if (Test-Path -LiteralPath $desktopDest) { Remove-Item -LiteralPath $desktopDest -Force }
    Set-KritaPlugin $false
    foreach ($key in $PainterKey, $SettingsKey) {
        if (Test-Path -LiteralPath $key) { Remove-Item -LiteralPath $key -Recurse -Force }
    }
    Write-Ok (T 'Krita Bridge is uninstalled. Your Painter projects are unchanged.' `
        'Krita Bridge est desinstalle. Tes projets Painter ne sont pas modifies.')
    foreach ($sessions in (Join-Path $env:LOCALAPPDATA 'KritaBridge\sessions'), (Join-Path $env:TEMP 'KritaBridge\sessions')) {
        if (Test-Path -LiteralPath $sessions) { Write-Host (T "  Your old paint-overs (.ora) are still here: $sessions" "  Tes anciens paint overs (.ora) sont encore ici : $sessions") }
    }
}

Write-Host ''
Write-Host '=== Krita Bridge ===' -ForegroundColor Cyan
try {
    if ($Uninstall) { Invoke-Uninstall } else { Invoke-Install }
} catch {
    Write-Host ''
    Write-Host "  $(T 'ERROR' 'ERREUR') : $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
