; TableViewer — Inno Setup script.
;
; Сборка (из корня репозитория, нужен dist\TableViewer.exe):
;   iscc /DAppVersion=1.0.10 packaging\TableViewer.iss
; Результат: dist\installer\TableViewer-Setup-<версия>.exe
;
; Установка per-user (без прав администратора) в %LOCALAPPDATA%\Programs\TableViewer.
; Ассоциации файлов регистрируются в HKCU (текущий пользователь).

#ifndef AppVersion
  #define AppVersion "1.0.10"
#endif

[Setup]
AppId={{3312D1BF-69B3-5052-8436-AD7DF4D4CEC1}
AppName=TableViewer
AppVersion={#AppVersion}
AppVerName=TableViewer {#AppVersion}
AppPublisher=TableViewer
AppPublisherURL=https://github.com/Demiyanvp/Table-viewer
AppSupportURL=https://github.com/Demiyanvp/Table-viewer/issues
AppUpdatesURL=https://github.com/Demiyanvp/Table-viewer/releases
DefaultDirName={localappdata}\Programs\TableViewer
DefaultGroupName=TableViewer
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE
OutputDir=..\dist\installer
OutputBaseFilename=TableViewer-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=TableViewer {#AppVersion}
UninstallDisplayIcon={app}\TableViewer.exe
ChangesAssociations=yes
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "ukrainian"; MessagesFile: "compiler:Languages\Ukrainian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "associatefiles"; Description: "Сопоставить TableViewer с поддерживаемыми файлами (PDF, PPTX, DOCX, XLSX, TXT, картинки, CBZ и др.)"; GroupDescription: "Ассоциации файлов:"

[Files]
Source: "..\dist\TableViewer.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\TableViewer"; Filename: "{app}\TableViewer.exe"
Name: "{group}\Удалить TableViewer"; Filename: "{uninstallexe}"
Name: "{autodesktop}\TableViewer"; Filename: "{app}\TableViewer.exe"; Tasks: desktopicon

[Registry]
; ПрогИд TableViewer.Document и обработчик открытия.
Root: HKCU; Subkey: "Software\Classes\TableViewer.Document"; ValueType: string; ValueName: ""; ValueData: "TableViewer Document"; Flags: uninsdeletekey; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\TableViewer.Document\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\TableViewer.exe,0"; Flags: uninsdeletekey; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\TableViewer.Document\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\TableViewer.exe"" ""%1"""; Flags: uninsdeletekey; Tasks: associatefiles
; Расширения -> ProgId (поддерживаемые форматы приложения).
Root: HKCU; Subkey: "Software\Classes\.pdf"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.pptx"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.ppt"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.odp"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.docx"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.doc"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.odt"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.xlsx"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.xls"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.ods"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.csv"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.tsv"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.txt"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.md"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.rtf"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.png"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.jpg"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.jpeg"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.webp"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.bmp"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.gif"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.svg"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.tif"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.tiff"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles
Root: HKCU; Subkey: "Software\Classes\.cbz"; ValueType: string; ValueName: ""; ValueData: "TableViewer.Document"; Flags: uninsdeletevalue; Tasks: associatefiles

[Run]
Filename: "{app}\TableViewer.exe"; Description: "Запустить TableViewer"; Flags: nowait postinstall skipifsilent
