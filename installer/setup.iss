; Inno Setup script for PhoneBot desktop installer.
; Build:  iscc installer\setup.iss   (after: pyinstaller PhoneBot.spec)
; Branding is NEUTRAL - seller rebrands at delivery via /DPB_BRAND=... /DPB_VERSION=...

#ifndef PB_BRAND
  #define PB_BRAND "PhoneBot"
#endif
#ifndef PB_VERSION
  #define PB_VERSION "1.0.0"
#endif
#ifndef PB_PUBLISHER
  #define PB_PUBLISHER "Your Company"
#endif

[Setup]
; Brand-unique AppId: each /DPB_BRAND delivery is its own product (separate
; uninstall entry + Start Menu group); same brand re-install = in-place upgrade.
AppId={{8F3C2A91-4B7E-4D2A-9C11-PHONEBOT00001-{#PB_BRAND}
AppName={#PB_BRAND}
AppVersion={#PB_VERSION}
AppPublisher={#PB_PUBLISHER}
DefaultDirName={autopf}\{#PB_BRAND}
DefaultGroupName={#PB_BRAND}
UninstallDisplayIcon={app}\PhoneBot.exe
OutputDir=Output
OutputBaseFilename={#PB_BRAND}-Setup-{#PB_VERSION}
; zip: vendor blobs are pre-compressed; lzma2 on 4GB of model weights takes 30min+ for ~0 gain
Compression=zip
SolidCompression=no
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; PyInstaller onedir output
Source: "..\dist\PhoneBot\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
; Vendor assets (big binaries live beside exe so paths.vendor_dir() finds them)
Source: "..\vendor\*"; DestDir: "{app}\vendor"; Flags: recursesubdirs ignoreversion
; Docs
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\SETUP_GUIDE.md"; DestDir: "{app}"; Flags: ignoreversion isreadme
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#PB_BRAND}"; Filename: "{app}\PhoneBot.exe"
Name: "{autodesktop}\{#PB_BRAND}"; Filename: "{app}\PhoneBot.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\PhoneBot.exe"; Description: "Launch {#PB_BRAND}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; User data lives in %LOCALAPPDATA%\PhoneBot - leave DB intact unless user removes it
Type: filesandordirs; Name: "{app}\vendor"
; Runtime logs / anything the app wrote beside the exe
Type: files; Name: "{app}\*.log"
Type: filesandordirs; Name: "{app}"
