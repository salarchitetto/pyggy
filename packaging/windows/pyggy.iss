; Inno Setup script: dist\Pyggy-Setup-<version>.exe from the PyInstaller folder build\dist\Pyggy.
; Installs for the current user only, so no administrator password is needed.
; Build:  iscc /DMyAppVersion=0.1.0 packaging\windows\pyggy.iss

#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

[Setup]
AppId={{6B8E2F0A-3C1D-4E7B-9A52-5D0C8F4B7E21}
AppName=Pyggy
AppVersion={#MyAppVersion}
AppVerName=Pyggy {#MyAppVersion}
AppPublisher=pyggy contributors
AppPublisherURL=https://github.com/salarchitetto/pyggy
AppSupportURL=https://github.com/salarchitetto/pyggy/issues
DefaultDirName={autopf}\Pyggy
DefaultGroupName=Pyggy
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\..\dist
OutputBaseFilename=Pyggy-Setup-{#MyAppVersion}
SetupIconFile=pyggy.ico
UninstallDisplayIcon={app}\Pyggy.exe
UninstallDisplayName=Pyggy
LicenseFile=..\..\LICENSE
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Put a Pyggy shortcut on the desktop"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\..\build\dist\Pyggy\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Pyggy"; Filename: "{app}\Pyggy.exe"
Name: "{autodesktop}\Pyggy"; Filename: "{app}\Pyggy.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Pyggy.exe"; Description: "Open Pyggy now"; Flags: nowait postinstall skipifsilent

; Your data folder and the keys in Credential Manager are left alone on uninstall,
; so reinstalling keeps everything. Delete them from Settings > Your data first if you want.
