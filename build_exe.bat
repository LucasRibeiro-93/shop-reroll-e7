@echo off
rem Gera dist\SecretShopBot\SecretShopBot.exe (a interface, sem precisar de Python instalado).
rem A pasta inteira e o que vai no zip "windows" da release; o workflow de release faz o mesmo.
setlocal
cd /d "%~dp0"
chcp 65001 >nul

if not exist ".venv\Scripts\python.exe" (
    echo Criando ambiente virtual .venv ...
    py -3 -m venv .venv || python -m venv .venv || goto :fail
)
".venv\Scripts\python.exe" -m pip install -q -e ".[template,mss,gui,build]" || goto :fail
".venv\Scripts\python.exe" -m PyInstaller packaging\SecretShopBot.spec --noconfirm --clean || goto :fail
copy /y config.example.yaml dist\SecretShopBot\ >nul || goto :fail
copy /y README.md dist\SecretShopBot\ >nul || goto :fail
copy /y LICENSE dist\SecretShopBot\LICENSE.txt >nul || goto :fail
echo.
echo Pronto: dist\SecretShopBot\SecretShopBot.exe
pause
exit /b 0

:fail
echo Falha ao gerar o executavel.
pause
exit /b 1
