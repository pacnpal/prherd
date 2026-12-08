; Inno Setup script for prherd's Windows installer.
;
;   python packaging/build.py --version 1.2.0                     # first: dist\prherd and build\prherd.ico
;   ISCC /DVersion=1.2.0 /DArch=x64 packaging\windows.iss         # writes out\prherd-1.2.0-windows-x64-setup.exe
;
; Arch is x64, arm64 or x86, matching the build it packages. The installer installs for the
; current user by default (%LOCALAPPDATA%\Programs\prherd, no admin prompt) and offers all users
; instead. It adds a Start menu entry, an optional desktop shortcut and an uninstaller. It isn't
; code-signed: see docs/releasing.md.

#ifndef Version
  #error Pass the version: ISCC /DVersion=1.2.0 /DArch=x64 packaging\windows.iss
#endif
#ifndef Arch
  #error Pass the architecture: /DArch=x64, arm64 or x86
#endif

[Setup]
; Never change AppId: Windows matches upgrades and the uninstaller to it.
AppId={{ED723C6A-5555-4C49-893D-31BA9730A4BB}
AppName=prherd
AppVersion={#Version}
AppPublisher=pacnpal
AppPublisherURL=https://github.com/pacnpal/prherd
AppSupportURL=https://github.com/pacnpal/prherd/issues
AppUpdatesURL=https://github.com/pacnpal/prherd/releases
DefaultDirName={autopf}\prherd
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
SetupIconFile=..\build\prherd.ico
UninstallDisplayIcon={app}\prherd.exe
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
OutputDir=..\out
OutputBaseFilename=prherd-{#Version}-windows-{#Arch}-setup
#if Arch == "x64"
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#elif Arch == "arm64"
ArchitecturesAllowed=arm64
ArchitecturesInstallIn64BitMode=arm64
#endif

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; An upgrade replaces the bundled Python rather than leaving the old version's files beside it.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\prherd\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\prherd"; Filename: "{app}\prherd.exe"
Name: "{autodesktop}\prherd"; Filename: "{app}\prherd.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\prherd.exe"; Description: "{cm:LaunchProgram,prherd}"; Flags: nowait postinstall skipifsilent
