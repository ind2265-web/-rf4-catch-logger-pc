@echo off
chcp 65001 >nul
setlocal EnableExtensions
pushd "%~dp0"
title RF4 조과 기록기 PC판

if not exist "server.py" (
  echo [안내] zip 압축을 풀지 않고 실행하셨거나 server.py 파일이 같은 폴더에 없습니다!
  echo        다운로드한 zip 파일에 우클릭 → [압축 풀기] 한 뒤, 풀린 폴더 안의 start.bat을 실행해 주세요.
  pause
  exit /b 1
)

echo ============================================================
echo   RF4 조과 기록기 — Windows PC 네이티브 판
echo ============================================================
echo.

set "PY="
py -3 --version >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto have_py
python --version >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY goto have_py
python3 --version >nul 2>nul
if not errorlevel 1 set "PY=python3"
if defined PY goto have_py

echo [안내] Python 3.9 이상이 필요합니다. (지금은 찾을 수 없습니다)
echo.
where winget >nul 2>nul
if errorlevel 1 goto no_winget

choice /c YN /m "지금 winget으로 Python 3.12를 설치할까요? (Y=설치 / N=종료)"
if errorlevel 2 goto no_python
echo.
echo [설치] winget install Python.Python.3.12 ...
winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
if errorlevel 1 goto no_winget
echo.
echo Python 설치가 끝났습니다. 이 창을 닫고 start.bat을 다시 실행해 주세요.
pause
exit /b 0

:no_winget
echo.
echo [안내] https://www.python.org/downloads/ 에서 Python 3.12 이상을 설치해 주세요.
echo        설치 화면에서 "Add python.exe to PATH" 를 꼭 체크한 뒤 start.bat을 다시 실행하세요.
pause
exit /b 1

:no_python
pause
exit /b 1

:have_py
if not exist ".venv\Scripts\python.exe" (
  echo [1/3] 가상환경 .venv 를 만듭니다...
  %PY% -m venv .venv
  if errorlevel 1 goto venv_fail
)
set "VPY=.venv\Scripts\python.exe"

echo [2/3] 필요한 패키지(mss, pillow)를 확인합니다...
"%VPY%" -m pip install --disable-pip-version-check -q mss pillow
if errorlevel 1 goto pip_fail

echo [3/3] 서버를 시작합니다 — 브라우저가 http://127.0.0.1:47821 로 자동으로 열립니다.
echo       게임 중 이 검은 창은 최소화해 두세요. 창을 닫으면 서버가 종료됩니다.
echo.
"%VPY%" server.py
echo.
echo 서버가 종료되었습니다.
pause
exit /b 0

:venv_fail
echo [오류] 가상환경(.venv)을 만들지 못했습니다. Python 설치 상태를 확인하세요.
pause
exit /b 1

:pip_fail
echo [오류] 패키지 설치에 실패했습니다. 인터넷 연결을 확인한 뒤 다시 실행하세요.
echo        (필요 패키지: mss, pillow)
pause
exit /b 1
