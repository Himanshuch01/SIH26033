@echo off
:: Run the daily data.gov.in mandi-price fetch for Fasal Bazaar.
::
:: Schedule this with Windows Task Scheduler (run daily, e.g. 06:00).
:: Set DATA_GOV_API_KEY in the Task Scheduler action's Environment Variables,
:: OR add it to your Windows System Environment Variables.
:: DO NOT put the API key in this file.
::
:: Logs are written to: <project>\logs\fetch_prices.log

setlocal

:: Resolve paths relative to this script's location
set "SCRIPT_DIR=%~dp0"
set "PROJECT_DIR=%SCRIPT_DIR%.."
set "VENV_ACTIVATE=%PROJECT_DIR%\venv\Scripts\activate.bat"
set "MANAGE=%PROJECT_DIR%\manage.py"
set "LOGDIR=%PROJECT_DIR%\logs"
set "LOGFILE=%LOGDIR%\fetch_prices.log"

:: Create log directory if it does not exist
if not exist "%LOGDIR%" mkdir "%LOGDIR%"

echo === %date% %time% === >> "%LOGFILE%"

:: Activate virtual environment if present
if exist "%VENV_ACTIVATE%" (
    call "%VENV_ACTIVATE%"
) else (
    echo WARNING: venv not found at %VENV_ACTIVATE%, using system Python >> "%LOGFILE%"
)

python "%MANAGE%" fetch_prices >> "%LOGFILE%" 2>&1
set EXIT_CODE=%ERRORLEVEL%

echo Exit code: %EXIT_CODE% >> "%LOGFILE%"
echo === done === >> "%LOGFILE%"

endlocal
exit /b %EXIT_CODE%
