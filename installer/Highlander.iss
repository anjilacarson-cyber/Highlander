#define MyAppName "Highlander"
#ifndef MyAppVersion
  #define MyAppVersion "1.0.1"
#endif
#define MyAppPublisher "Highlander"
#define MyAppExeName "Highlander.exe"

[Setup]
AppId={{8DCD64BB-2A80-4F4C-9F0D-7F0C58C9B8E1}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\Highlander
DefaultGroupName=Highlander
OutputDir=..\release
OutputBaseFilename=Highlander-Setup
ArchitecturesInstallIn64BitMode=x64
Compression=lzma
SolidCompression=yes
WizardStyle=modern

[Files]
Source: "..\dist\Highlander\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Highlander"; Filename: "{app}\Highlander.exe"
Name: "{autodesktop}\Highlander"; Filename: "{app}\Highlander.exe"

[Run]
Filename: "{app}\Highlander.exe"; Description: "Launch Highlander"; Flags: postinstall nowait skipifsilent
