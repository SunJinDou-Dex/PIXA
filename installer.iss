; PIXA – Inno Setup 7 script, modelled on VOXA and TEXA. Run via build.bat.
; The large parts are not inside: setup loads them from sunjindou.de (SHA-256 checked), see tools\downloads.py.
; Version and publisher come from dist\Pixa\Pixa.exe (pixa_report.py -> pyinstaller.spec -> EXE).
#define MyAppName      "Pixa"
#define MyAppExeName   "Pixa.exe"
#define MyAppSource    "dist\Pixa"
#define MyAppExe       AddBackslash(SourcePath) + MyAppSource + "\" + MyAppExeName
#if !FileExists(MyAppExe)
  #error "dist\Pixa\Pixa.exe is missing – run build.bat"
#endif
#define MyAppVersion   GetFileProductVersionString(MyAppExe)
#define MyAppPublisher GetFileCompanyString(MyAppExe)
#define MyAppUserModelID "SunJinDou.PIXA"
#ifndef PixaDownloadBase
  ; for tests: ISCC /DPixaDownloadBase=http://127.0.0.1:8765/
  #define PixaDownloadBase "https://sunjindou.de/pixa/"
#endif

[Setup]
; NEVER change the AppId, otherwise a later setup will not find the old installation.
AppId={{7D0E5C1A-93B4-4F6E-A2C8-51E6F0B7D924}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://sunjindou.de
AppCopyright=© 2026 {#MyAppPublisher} – GPL-3.0-or-later
LicenseFile=LICENSE.txt
VersionInfoVersion={#MyAppVersion}
VersionInfoProductName={#MyAppName}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} Setup
; no administrator rights needed; "for all users" can be chosen in the dialog
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DefaultDirName={autopf}\{#MyAppName}
DisableDirPage=no
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
SetupIconFile=ui\pixa.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName} {#MyAppVersion}
OutputDir=Installer
OutputBaseFilename=Pixa-{#MyAppVersion}-Setup
Compression=lzma2/max
SolidCompression=yes
; the graphics part is a ZIP archive
ArchiveExtraction=full
SetupLogging=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
; always ask for the language; the Windows display language is preselected
ShowLanguageDialog=yes
LanguageDetectionMethod=uilanguage

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "it"; MessagesFile: "compiler:Languages\Italian.isl"
Name: "pt"; MessagesFile: "compiler:Languages\Portuguese.isl"
Name: "nl"; MessagesFile: "compiler:Languages\Dutch.isl"
Name: "pl"; MessagesFile: "compiler:Languages\Polish.isl"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "tr"; MessagesFile: "compiler:Languages\Turkish.isl"
Name: "zh"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "ja"; MessagesFile: "compiler:Languages\Japanese.isl"
Name: "ko"; MessagesFile: "compiler:Languages\Korean.isl"
Name: "ar"; MessagesFile: "compiler:Languages\Arabic.isl"

[CustomMessages]
en.TypeFull=Everything (needs an NVIDIA graphics card)
en.TypeOnline=Online providers only
en.TypeCustom=Custom
en.CompGpu=Images on your own graphics card (PyTorch, NVIDIA)
en.CompFlux=Image model FLUX 3 Klein
en.DeleteUserData=Do you also want to delete your personal PIXA data?%n%nThis includes settings, saved API keys, logs and models loaded by PIXA in:%n%1%n%nYour images are not affected.
de.TypeFull=Alles (braucht eine NVIDIA-Grafikkarte)
de.TypeOnline=Nur Online-Anbieter
de.TypeCustom=Benutzerdefiniert
de.CompGpu=Bilder auf der eigenen Grafikkarte (PyTorch, NVIDIA)
de.CompFlux=Bildmodell FLUX 3 Klein
de.DeleteUserData=Sollen auch deine persönlichen PIXA-Daten gelöscht werden?%n%nDas sind Einstellungen, gespeicherte API-Keys, Protokolle und von PIXA geladene Modelle in:%n%1%n%nDeine Bilder bleiben erhalten.
fr.TypeFull=Tout (nécessite une carte graphique NVIDIA)
fr.TypeOnline=Fournisseurs en ligne uniquement
fr.TypeCustom=Personnalisée
fr.CompGpu=Images sur votre carte graphique (PyTorch, NVIDIA)
fr.CompFlux=Modèle d’image FLUX 3 Klein
fr.DeleteUserData=Voulez-vous aussi supprimer vos données personnelles PIXA ?%n%nCela comprend les réglages, les clés API enregistrées, les journaux et les modèles téléchargés par PIXA dans :%n%1%n%nVos images ne sont pas concernées.
es.TypeFull=Todo (necesita una tarjeta gráfica NVIDIA)
es.TypeOnline=Solo proveedores en línea
es.TypeCustom=Personalizada
es.CompGpu=Imágenes en tu tarjeta gráfica (PyTorch, NVIDIA)
es.CompFlux=Modelo de imagen FLUX 3 Klein
es.DeleteUserData=¿Quieres eliminar también tus datos personales de PIXA?%n%nIncluye los ajustes, las claves API guardadas, los registros y los modelos descargados por PIXA en:%n%1%n%nTus imágenes no se ven afectadas.
it.TypeFull=Tutto (richiede una scheda grafica NVIDIA)
it.TypeOnline=Solo fornitori online
it.TypeCustom=Personalizzata
it.CompGpu=Immagini sulla tua scheda grafica (PyTorch, NVIDIA)
it.CompFlux=Modello immagini FLUX 3 Klein
it.DeleteUserData=Vuoi eliminare anche i tuoi dati personali di PIXA?%n%nSono comprese le impostazioni, le chiavi API salvate, i registri e i modelli scaricati da PIXA in:%n%1%n%nLe tue immagini non vengono toccate.
pt.TypeFull=Tudo (requer uma placa gráfica NVIDIA)
pt.TypeOnline=Apenas fornecedores online
pt.TypeCustom=Personalizada
pt.CompGpu=Imagens na sua placa gráfica (PyTorch, NVIDIA)
pt.CompFlux=Modelo de imagem FLUX 3 Klein
pt.DeleteUserData=Quer também eliminar os seus dados pessoais do PIXA?%n%nInclui as definições, as chaves API guardadas, os registos e os modelos transferidos pelo PIXA em:%n%1%n%nAs suas imagens não são afetadas.
nl.TypeFull=Alles (vereist een NVIDIA-videokaart)
nl.TypeOnline=Alleen online aanbieders
nl.TypeCustom=Aangepast
nl.CompGpu=Beelden op je eigen videokaart (PyTorch, NVIDIA)
nl.CompFlux=Beeldmodel FLUX 3 Klein
nl.DeleteUserData=Wil je ook je persoonlijke PIXA-gegevens verwijderen?%n%nDit zijn de instellingen, opgeslagen API-sleutels, logboeken en door PIXA gedownloade modellen in:%n%1%n%nJe beelden blijven behouden.
pl.TypeFull=Wszystko (wymaga karty graficznej NVIDIA)
pl.TypeOnline=Tylko dostawcy online
pl.TypeCustom=Niestandardowa
pl.CompGpu=Obrazy na własnej karcie graficznej (PyTorch, NVIDIA)
pl.CompFlux=Model obrazu FLUX 3 Klein
pl.DeleteUserData=Czy usunąć także Twoje dane osobiste PIXA?%n%nObejmuje to ustawienia, zapisane klucze API, dzienniki i modele pobrane przez PIXA w:%n%1%n%nTwoje obrazy pozostaną.
ru.TypeFull=Всё (нужна видеокарта NVIDIA)
ru.TypeOnline=Только онлайн-провайдеры
ru.TypeCustom=Выборочно
ru.CompGpu=Изображения на своей видеокарте (PyTorch, NVIDIA)
ru.CompFlux=Модель изображений FLUX 3 Klein
ru.DeleteUserData=Удалить также ваши личные данные PIXA?%n%nЭто настройки, сохранённые ключи API, журналы и загруженные PIXA модели в папке:%n%1%n%nВаши изображения останутся.
tr.TypeFull=Tümü (NVIDIA ekran kartı gerekir)
tr.TypeOnline=Yalnızca çevrimiçi sağlayıcılar
tr.TypeCustom=Özel
tr.CompGpu=Kendi ekran kartında görseller (PyTorch, NVIDIA)
tr.CompFlux=Görsel modeli FLUX 3 Klein
tr.DeleteUserData=Kişisel PIXA verileriniz de silinsin mi?%n%nBuna ayarlar, kayıtlı API anahtarları, günlükler ve PIXA’nın indirdiği modeller dahildir:%n%1%n%nGörselleriniz etkilenmez.
zh.TypeFull=全部（需要 NVIDIA 显卡）
zh.TypeOnline=仅在线服务商
zh.TypeCustom=自定义
zh.CompGpu=用本机显卡生成图像（PyTorch，NVIDIA）
zh.CompFlux=图像模型 FLUX 3 Klein
zh.DeleteUserData=是否同时删除您的 PIXA 个人数据？%n%n包括设置、已保存的 API 密钥、日志以及 PIXA 下载的模型，位于：%n%1%n%n您的图像不受影响。
ja.TypeFull=すべて（NVIDIA グラフィックカードが必要）
ja.TypeOnline=オンラインサービスのみ
ja.TypeCustom=カスタム
ja.CompGpu=自分のグラフィックカードで画像を作成（PyTorch、NVIDIA）
ja.CompFlux=画像モデル FLUX 3 Klein
ja.DeleteUserData=PIXA の個人データも削除しますか？%n%n設定、保存された API キー、ログ、PIXA がダウンロードしたモデルが対象です：%n%1%n%n作成した画像は削除されません。
ko.TypeFull=전체(NVIDIA 그래픽 카드 필요)
ko.TypeOnline=온라인 서비스만
ko.TypeCustom=사용자 지정
ko.CompGpu=내 그래픽 카드로 이미지 생성(PyTorch, NVIDIA)
ko.CompFlux=이미지 모델 FLUX 3 Klein
ko.DeleteUserData=개인 PIXA 데이터도 삭제하시겠습니까?%n%n설정, 저장된 API 키, 로그, PIXA가 다운로드한 모델이 해당됩니다:%n%1%n%n이미지는 그대로 유지됩니다.
ar.TypeFull=كل شيء (يتطلب بطاقة رسومات NVIDIA)
ar.TypeOnline=المزوّدون عبر الإنترنت فقط
ar.TypeCustom=مخصص
ar.CompGpu=الصور على بطاقة الرسومات لديك (PyTorch، NVIDIA)
ar.CompFlux=نموذج الصور FLUX 3 Klein
ar.DeleteUserData=هل تريد أيضًا حذف بيانات PIXA الشخصية؟%n%nيشمل ذلك الإعدادات ومفاتيح API المحفوظة والسجلات والنماذج التي نزّلها PIXA في:%n%1%n%nلن تتأثر صورك.

; sizes and [Files] entries of the downloads
#include AddBackslash(SourcePath) + "build\downloads.iss"

[Types]
Name: "full"; Description: "{cm:TypeFull}"
Name: "online"; Description: "{cm:TypeOnline}"
Name: "custom"; Description: "{cm:TypeCustom}"; Flags: iscustom

[Components]
Name: "program"; Description: "PIXA"; Types: full online custom; Flags: fixed
Name: "gpu"; Description: "{cm:CompGpu}"; Types: full; ExtraDiskSpaceRequired: {#GpuZipSize}
Name: "gpu\flux3"; Description: "{cm:CompFlux}"; Types: full; Flags: dontinheritcheck

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; updates replace the old Python runtime completely – but never touch a folder that is not PIXA's
Type: filesandordirs; Name: "{app}\_internal"; Check: IsPixaUpdate
; an older graphics part is replaced as a whole; deselected parts are removed
Type: filesandordirs; Name: "{app}\gpu"; Check: IsPixaUpdate and GpuMissing
Type: filesandordirs; Name: "{app}\gpu"; Components: not gpu; Check: IsPixaUpdate
Type: filesandordirs; Name: "{app}\models\flux-3-image-klein"; Components: not gpu\flux3; Check: IsPixaUpdate

[Files]
Source: "{#MyAppSource}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs


[UninstallDelete]
; Python writes its cache into gpu
Type: filesandordirs; Name: "{app}\gpu"
Type: filesandordirs; Name: "{app}\models\flux-3-image-klein"
Type: dirifempty; Name: "{app}\models"

[Registry]
; PIXA starts in the language chosen here until another one is picked in the program
Root: HKCU; Subkey: "Software\SunJinDou\PIXA"; ValueType: string; ValueName: "Language"; ValueData: "{language}"; Flags: uninsdeletekey

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; AppUserModelID: "{#MyAppUserModelID}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; AppUserModelID: "{#MyAppUserModelID}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent

[Code]
var
  FluxPage: Integer;

// Without an NVIDIA driver the graphics part is useless: preselect "online providers only"
procedure InitializeWizard;
var
  Page: TOutputMsgWizardPage;
begin
  Page := CreateOutputMsgPage(wpSelectComponents, 'FLUX 3 Klein', 'FLUX Kommunity License',
    'This FLUX Model is licensed by Black Forest Labs Inc. under the FLUX Kommunity License. ' +
    'Copyright Black Forest Labs Inc. IN NO EVENT SHALL BLACK FOREST LABS INC. BE LIABLE FOR ANY CLAIM, DAMAGES OR ' +
    'OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION ' +
    'WITH USE OF THIS MODEL.' + #13#10#13#10 +
    'Your rights to use the model are granted directly by Black Forest Labs Inc. By downloading it you agree to the ' +
    'license:' + #13#10 + '{#PixaDownloadBase}flux3/v1/LICENSE.md');
  FluxPage := Page.ID;
  if (not FileExists(ExpandConstant('{sys}\nvcuda.dll'))) and (WizardForm.PrevAppDir = '') then
  begin
    WizardForm.TypesCombo.ItemIndex := 1;
    WizardForm.TypesCombo.OnChange(WizardForm.TypesCombo);
  end;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = FluxPage) and not WizardIsComponentSelected('gpu\flux3');
end;

function GpuMissing: Boolean;
begin
  Result := not FileExists(ExpandConstant('{app}\gpu\{#GpuMarker}'));
end;

// Already loaded and complete? Then an update does not load it again.
function FileMissing(const Name, Size: String): Boolean;
var
  Found: Int64;
begin
  Result := (not FileSize64(ExpandConstant('{app}\') + Name, Found)) or (Found <> StrToInt64(Size));
end;

function IsPixaUpdate: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\{#MyAppExeName}'));
end;

// Personal data stays on updates. On uninstall the user is asked (default: keep).
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\Pixa');
    if DirExists(DataDir) and (not UninstallSilent) then
      if MsgBox(FmtMessage(CustomMessage('DeleteUserData'), [DataDir]),
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
  end;
end;
