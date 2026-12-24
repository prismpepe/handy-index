@echo off
rem 試験と exe の作成のあと、配布用の zip を作る
cd /d "%~dp0"
call "%~dp0build.cmd"
if not exist dist\HandyIndex.exe exit /b 1
..\HandyConvert\.venv\Scripts\python tools\make_release.py
