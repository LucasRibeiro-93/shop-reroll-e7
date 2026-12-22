@echo off
rem Interface grafica: verificar o sistema, testar sem gastar e rodar, com o log ao vivo.
setlocal
cd /d "%~dp0"
chcp 65001 >nul

if not exist ".venv\Scripts\python.exe" (
    echo Criando ambiente virtual .venv ...
    py -3 -m venv .venv || python -m venv .venv || goto :fail
)
".venv\Scripts\python.exe" -c "import cv2" 2>nul || ".venv\Scripts\python.exe" -m pip install -q -e ".[template,mss]" || goto :fail

".venv\Scripts\python.exe" -c "import tkinter" 2>nul || goto :notk
start "" ".venv\Scripts\pythonw.exe" -m secret_shop_bot.gui %*
exit /b 0

:notk
echo O Python instalado nao tem o tkinter, que a interface usa.
echo Reinstale o Python pelo python.org com a opcao "tcl/tk and IDLE" marcada.
echo Os arquivos run_check.bat, run_dryrun.bat e run_bot.bat funcionam sem ele.
pause
exit /b 1

:fail
echo Falha ao preparar o ambiente Python.
pause
exit /b 1
