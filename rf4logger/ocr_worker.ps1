# ============================================================================
#  RF4 조과 기록기 PC판 — Windows 내장 OCR (Windows.Media.Ocr) 상주 워커
#
#  Python(ocr.py) 이 이 스크립트를 PowerShell 프로세스 하나로 띄워 두고
#  한 줄에 하나씩 {"id":N,"path":"C:\\...\\img.png"} 를 보내면
#  {"id":N,"ok":true,"text":"...","lines":[...],"lang":"ko-KR","ms":123}
#  를 한 줄로 돌려줍니다. (매 호출마다 PowerShell/WinRT 를 새로 띄우지 않아
#  150~300ms 안에 끝납니다.)
#
#  ※ Windows 10/11 에 기본 내장된 Windows PowerShell 5.1 에서 동작합니다.
#    한국어 OCR 언어 팩이 없으면 엔진을 만들지 못하고 ready 줄에 ok=false 로 알립니다.
# ============================================================================

$ErrorActionPreference = 'Stop'
try {
  [Console]::InputEncoding  = [System.Text.Encoding]::UTF8
  [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
  $OutputEncoding = [System.Text.Encoding]::UTF8
} catch { }

function Emit($obj) {
  $json = $obj | ConvertTo-Json -Compress -Depth 5
  [Console]::Out.WriteLine($json)
  [Console]::Out.Flush()
}

try {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime | Out-Null

  $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
  $null = [Windows.Storage.FileAccessMode, Windows.Storage, ContentType=WindowsRuntime]
  $null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
  $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
  $null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
  $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
  $null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
  $null = [Windows.Globalization.Language, Windows.Foundation, ContentType=WindowsRuntime]

  $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
  })[0]

  function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
  }
} catch {
  Emit @{ ready = $true; ok = $false; error = ("WinRT 초기화 실패: " + $_.Exception.Message); langs = @(); lang = '' }
  exit 0
}

# ---------- 인식 가능한 언어 확인 + 한국어 엔진 준비 ----------
$langs = @()
try {
  $langs = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag })
} catch { $langs = @() }

$engine = $null
$langTag = ''
foreach ($tag in $langs) {
  if ($tag -eq 'ko-KR' -or $tag -like 'ko*') {
    try {
      $langObj = New-Object Windows.Globalization.Language $tag
      $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($langObj)
      if ($engine) { $langTag = $tag; break }
    } catch { }
  }
}
if (-not $engine) {
  try {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if ($engine) { $langTag = $engine.RecognizerLanguage.LanguageTag }
  } catch { }
}

$maxDim = 0
if ($engine) { try { $maxDim = $engine.MaxImageDimension } catch { $maxDim = 0 } }

Emit @{ ready = $true; ok = [bool]$engine; lang = $langTag; langs = $langs; maxDim = $maxDim }

if (-not $engine) { exit 0 }

# ---------- 요청 루프 (한 줄 = 요청 하나) ----------
while ($true) {
  $line = $null
  try { $line = [Console]::In.ReadLine() } catch { break }
  if ($null -eq $line) { break }
  $line = $line.Trim()
  if ($line -eq '') { continue }
  if ($line -eq 'quit' -or $line -eq 'exit') { break }

  $id = 0
  try {
    $req = $line | ConvertFrom-Json
    $id = [int]$req.id
    $path = [string]$req.path
    if (-not (Test-Path -LiteralPath $path)) { throw ("파일이 없습니다: " + $path) }

    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    try {
      $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
      $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
      try {
        $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
      } finally {
        if ($bitmap) { try { $bitmap.Dispose() } catch { } }
      }
    } finally {
      if ($stream) { try { $stream.Dispose() } catch { } }
    }
    $sw.Stop()

    $lines = @()
    foreach ($l in $result.Lines) { $lines += [string]$l.Text }
    Emit @{ id = $id; ok = $true; text = [string]$result.Text; lines = $lines; lang = $langTag; ms = [int]$sw.ElapsedMilliseconds }
  } catch {
    Emit @{ id = $id; ok = $false; error = $_.Exception.Message }
  }
}
