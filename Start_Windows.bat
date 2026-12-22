@echo off
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 goto usepython
py -3.12 --version >nul 2>&1
if errorlevel 1 goto try311
py -3.12 start.py
goto done
:try311
py -3.11 --version >nul 2>&1
if errorlevel 1 goto usepython
py -3.11 start.py
goto done
:usepython
python start.py
:done
if errorlevel 1 pause
