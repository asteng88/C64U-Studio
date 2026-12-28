; Inno Setup 6 installer script for C64U Studio (Windows x64)
; Compiles via ISCC.exe in GitHub Actions with icons\C64U Studio.ico embedded.

#ifndef AppVersion
  #define AppVersion "0.3.10"
#endif

#define AppName "C64U Studio"
#define AppPublisher "Station 88 Retro (asteng88)"
#define AppURL "https://github.com/asteng88/C64U-Studio"
#define AppExeName "C64U-Studio.exe"

[Setup]
AppId={{3A91C7E5-8F20-4B14-A732-1E55B9D00606}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
LicenseFile=..\..\LICENSE
OutputDir=..\..\release-artifacts
OutputBaseFilename=C64U-Studio-{#AppVersion}-windows-x64-setup
SetupIconFile=..\..\icons\C64U Studio.ico
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\..\dist\C64U-Studio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\{#AppExeName}"; Comment: "Commodore 64 Ultimate Multi-Language IDE & MCP Hardware Suite"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\{#AppExeName}"; Tasks: desktopicon; Comment: "Commodore 64 Ultimate Multi-Language IDE & MCP Hardware Suite"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent
