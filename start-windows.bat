@echo off
rem Starts Fluke 289 Logger. The first run downloads what is needed (about 100 MB).
cd /d "%~dp0"
if exist .venv\klar goto start

where py >nul 2>nul
if errorlevel 1 (
    echo Python is missing. Install it from https://www.python.org/downloads/ and try again.
    echo Python saknas. Installera det och forsok igen.
    pause
    exit /b 1
)
echo First run: downloading what is needed. This takes a few minutes ...
echo Forsta starten: hamtar det som behovs. Det tar nagra minuter ...
py -3 -m venv .venv
if errorlevel 1 goto fail
.venv\Scripts\python -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto fail
echo ok> .venv\klar

:start
.venv\Scripts\python -m fluke289
if errorlevel 1 goto fail
exit /b 0

:fail
echo.
echo Something went wrong, see the text above.
echo Nagot gick fel, se texten ovan.
pause
exit /b 1
