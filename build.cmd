@echo off
cd /d "%~dp0"
set PY=..\HandyConvert\.venv\Scripts\python
%PY% -m pytest -q
if errorlevel 1 exit /b 1
%PY% -c "import datetime; open('hs_build.py', 'w', encoding='utf-8').write('BUILD_DATE = %%r\n' %% datetime.datetime.now().strftime('%%Y-%%m-%%d %%H:%%M'))"
%PY% -m PyInstaller --noconfirm --onefile --windowed --name HandyIndex --add-data "ui.html;." --paths "..\HandyCore" --collect-submodules handy_core --collect-data handy_core handy_search.py
echo.
echo dist\HandyIndex.exe
