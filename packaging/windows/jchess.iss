; JChess Windows x86_64 per-user installer (Inno Setup 6.3+ / 6.7.4)
; Required ISCC defines:
;   /DAppVersion=0.1.0
;   /DStageDir=C:\...\pkg-windows       (same staged tree as portable ZIP, including python\)
;   /DRepoRoot=C:\...\jchess
;   /DOutputDir=C:\...\build\desktop
; Optional:
;   /DSigning=1 /Sjchesssign=<sign command>

#ifndef AppVersion
  #error AppVersion must be defined (/DAppVersion=X.Y.Z)
#endif
#ifndef StageDir
  #error StageDir must be defined (/DStageDir=<absolute path>)
#endif
#ifndef RepoRoot
  #error RepoRoot must be defined (/DRepoRoot=<repo root>)
#endif
#ifndef OutputDir
  #define OutputDir "."
#endif

#define MyAppName "JChess"
#define MyAppPublisher "Jing Yong Lee"
#define MyAppExeName "jchess.exe"
#define MyAppURL "https://github.com/JingYongLee/jchess"

[Setup]
AppId={{8E6B7E3C-2C4B-4F0B-9F6D-6A3B2D8A5C71}
AppName={#MyAppName}
AppVersion={#AppVersion}
AppVerName={#MyAppName} {#AppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
VersionInfoVersion={#AppVersion}
VersionInfoTextVersion={#AppVersion}
VersionInfoProductName={#MyAppName}
VersionInfoProductTextVersion={#AppVersion}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=JChess chess analysis and play workbench
VersionInfoCopyright=Copyright Jing Yong Lee
DefaultDirName={localappdata}\Programs\JChess
DisableDirPage=yes
UsePreviousAppDir=yes
DefaultGroupName=JChess
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#OutputDir}
OutputBaseFilename=jchess-{#AppVersion}-windows-x86_64-setup
SetupIconFile={#RepoRoot}\pkg\app_desktop\jchess.ico
UninstallDisplayName={#MyAppName} {#AppVersion}
UninstallDisplayIcon={app}\{#MyAppExeName}
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
ChangesAssociations=no
SetupLogging=yes
LicenseFile={#StageDir}\LICENSE
#ifdef Signing
SignTool=jchesssign
SignedUninstaller=yes
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Staged exe is pre-signed when signing is enabled; signonce avoids double-signing.
Source: "{#StageDir}\jchess.exe"; DestDir: "{app}"; Flags: ignoreversion signonce
Source: "{#StageDir}\assets\*"; DestDir: "{app}\assets"; Excludes: "*.pdb,*.obj,*.pyc,__pycache__"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#StageDir}\python\*"; DestDir: "{app}\python"; Excludes: "*.pdb,*.obj,*.pyc,__pycache__"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#StageDir}\scripts\desktop_host_helper.py"; DestDir: "{app}\scripts"; Flags: ignoreversion
Source: "{#StageDir}\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#StageDir}\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#StageDir}\README-WINDOWS.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\JChess\JChess"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeName}"; Comment: "JChess chess analysis and play workbench"
Name: "{userdesktop}\JChess"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,JChess}"; Flags: nowait postinstall skipifsilent

; INTENTIONALLY NO [UninstallDelete] FOR {localappdata}\jchess:
;   %LOCALAPPDATA%\jchess\jchess_state.db, engines\, cache\, python\site-packages, and weights\
;   are user data and MUST be preserved across upgrades and uninstalls.
[UninstallDelete]
Type: dirifempty; Name: "{app}"
