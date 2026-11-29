; Strata Windows Installer (Inno Setup 6)
; Build with: iscc.exe installer\strata.iss

#define MyAppName "Strata"
#define MyAppVersion "1.0.10"
#define MyAppPublisher "Strata Contributors"
#define MyAppURL "https://github.com/TechByte-300/Strata"

[Setup]
AppId={{8E5F2A7B-4C9D-4F1E-9B2A-7D6C3E1A5F04}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={localappdata}\{#MyAppName}
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=StrataSetup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
SetupIconFile=..\swarm_lm\ui\static\strata-icon.ico
LicenseFile=..\EULA.txt

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\pyproject.toml"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\run_swarm.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\EULA.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\swarm_lm\*"; DestDir: "{app}\swarm_lm"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "__pycache__,*.pyc"
Source: "install_strata.ps1"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "StrataBrandTool.cs"; DestDir: "{app}\installer"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\.venv\Scripts\Strata.exe"; Parameters: "run_swarm.py --mode real --dtype float16 --desktop"; WorkingDir: "{app}"; IconFilename: "{app}\swarm_lm\ui\static\strata-icon.ico"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\.venv\Scripts\Strata.exe"; Parameters: "run_swarm.py --mode real --dtype float16 --desktop"; WorkingDir: "{app}"; IconFilename: "{app}\swarm_lm\ui\static\strata-icon.ico"; Tasks: desktopicon

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\installer\install_strata.ps1"" -InstallDir ""{app}"" -SourceDir ""{app}"" -SkipLaunch"; StatusMsg: "Setting up isolated Python environment..."; Flags: runhidden waituntilterminated
Filename: "{app}\.venv\Scripts\Strata.exe"; Parameters: "run_swarm.py --mode real --dtype float16 --desktop"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent
