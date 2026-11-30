@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem XP-compatible: records only fixed native timing events, no URLs or headers.
if exist "%~dp0TubeLiviano.exe" (
  pushd "%~dp0"
) else if exist "%~dp0..\..\TubeLiviano.exe" (
  pushd "%~dp0..\.."
) else if exist "%~dp0..\build\portable\TubeLiviano.exe" (
  pushd "%~dp0..\build\portable"
) else (
  echo ERROR: extraiga todo el ZIP antes de ejecutar el diagnostico.
  exit /b 2
)
set "TL_REPORTS=%TEMP%\TubeLiviano-trace-%RANDOM%-%RANDOM%"
mkdir "%TL_REPORTS%" >nul 2>&1
if not exist "%TL_REPORTS%\." (
  echo ERROR: no se pudo crear el directorio temporal.
  popd
  exit /b 2
)
set "TUBELIVIANO_TRACE=%TL_REPORTS%\trace.tsv"
echo Busque o pegue un video publico, pulse Reproducir y cierre la ventana.
echo Opcional: pruebe el clip offline y luego un video en linea.
start "" /wait "%CD%\TubeLiviano.exe"
set "TL_EXIT=%ERRORLEVEL%"
ver >"%TL_REPORTS%\resultado.txt"
>>"%TL_REPORTS%\resultado.txt" echo Codigo de salida: %TL_EXIT%
>>"%TL_REPORTS%\resultado.txt" echo trace.tsv contiene eventos fijos y ticks del proceso.
echo Informes: %TL_REPORTS%
if not exist "%TUBELIVIANO_TRACE%" (
  echo ERROR: no se genero trace.tsv.
  popd
  exit /b 3
)
echo Envie solo trace.tsv y resultado.txt. No se registran enlaces ni credenciales.
popd
pause
exit /b %TL_EXIT%

