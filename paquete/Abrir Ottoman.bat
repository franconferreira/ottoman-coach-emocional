@echo off
chcp 65001 >nul
title Ottoman
cd /d "%~dp0"

rem Si se abrió desde adentro del .zip, Windows lo corre desde una carpeta temporal y no funciona
echo "%~dp0" | findstr /i /c:"\AppData\Local\Temp\" >nul
if not errorlevel 1 (
  echo.
  echo   Primero hay que descomprimir Ottoman.
  echo.
  echo   1. Cerra esta ventana.
  echo   2. Busca el archivo Ottoman.zip, hace clic derecho y elegi "Extraer todo".
  echo   3. Abri la carpeta que se crea y hace doble clic en "Abrir Ottoman".
  echo.
  pause
  exit /b
)

if not exist "python\python.exe" (
  echo.
  echo   Falta la carpeta "python". Volve a descomprimir Ottoman.zip completo.
  echo.
  pause
  exit /b
)

cls
echo.
echo   ====================================================
echo     Ottoman se esta abriendo en tu navegador.
echo.
echo     No cierres esta ventana mientras lo uses.
echo     Para salir de Ottoman, cerra esta ventana.
echo   ====================================================
echo.
"python\python.exe" "iniciar.py"
if errorlevel 1 (
  echo.
  echo   Algo fallo al abrir Ottoman. Saca una foto de esta ventana y mandasela a Franco.
  pause
)
