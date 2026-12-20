; The installer for the site: dist\DoriePlay-windows.exe (Inno Setup 6; build.ps1 runs it). It installs for this user only,
; so Windows asks for no administrator password. Not a zip: files unpacked from a downloaded zip keep Windows' "from the
; internet" mark, and .NET then refuses to load the window's libraries.
[Setup]
AppId={{E87DCE09-4DED-4093-B6B8-72D64054069C}
AppName=Dorie Play
AppVersion={#Version}
AppPublisher=Dorie Play
AppPublisherURL=https://dorieplay.com
DefaultDirName={autopf}\Dorie Play
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; the name in window.py (MUTEX): set-up and removal wait until the program is closed
AppMutex=DoriePlay.App
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\DoriePlay.exe
OutputDir=..\..\dist
OutputBaseFilename=DoriePlay-windows
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "uk"; MessagesFile: "compiler:Languages\Ukrainian.isl"
Name: "nl"; MessagesFile: "compiler:Languages\Dutch.isl"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[InstallDelete]
; a new version must not find old libraries; keys, sign-ins and plans are in %APPDATA%\Dorie Play and stay
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\DoriePlay\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Dorie Play"; Filename: "{app}\DoriePlay.exe"

[Run]
Filename: "{app}\DoriePlay.exe"; Description: "{cm:LaunchProgram,Dorie Play}"; Flags: nowait postinstall skipifsilent
