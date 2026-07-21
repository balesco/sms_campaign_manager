; Script Inno Setup — SMS Campaign Manager
; Doc: https://jrsoftware.org/ishelp/
; Compile avec le "Inno Setup Compiler" (ISCC.exe), APRÈS avoir lancé PyInstaller
; et obtenu le dossier dist\SMSCampaignManager\ à la racine du projet.

#define MyAppName "SMS Campaign Manager"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "SMSManager"
#define MyAppExeName "SMSCampaignManager.exe"

[Setup]
; Génère ton propre GUID (Inno Setup Compiler > Tools > Generate GUID) et
; remplace celui-ci — il doit être unique à ton application.
AppId={{E1A2B3C4-D5E6-4F7A-B9C0-D1E2F3A4B5C6}}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=installer_output
OutputBaseFilename=SMSCampaignManager-Setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64
PrivilegesRequired=admin
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "Créer un raccourci sur le Bureau"; GroupDescription: "Raccourcis :"; Flags: unchecked

[Files]
; Le dossier produit par PyInstaller (COLLECT), à la racine du projet.
Source: "..\dist\SMSCampaignManager\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Désinstaller {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Lancer {#MyAppName}"; Flags: nowait postinstall skipifsilent
