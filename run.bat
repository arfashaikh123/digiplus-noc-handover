@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title DigiPlus NOC - Night Shift Handover

echo ============================================================
echo   DigiPlus NOC - IT Night Shift Handover  (NOC-5900)
echo ============================================================
echo.

rem --- 1. Python environment -----------------------------------
if not exist ".venv\Scripts\python.exe" (
    echo [1/5] Creating Python 3.11 virtual environment...
    py -3.11 -m venv .venv || python -m venv .venv
    if errorlevel 1 (
        echo ERROR: could not create .venv - install Python 3.11+ from https://www.python.org
        pause
        exit /b 1
    )
) else (
    echo [1/5] Virtual environment found.
)

if not exist ".venv\.deps_done" (
    echo       Installing backend dependencies ^(first run only^)...
    ".venv\Scripts\python.exe" -m pip install -q -r backend\requirements.txt
    if errorlevel 1 (
        echo ERROR: pip install failed.
        pause
        exit /b 1
    )
    type nul > ".venv\.deps_done"
)

rem --- 2. Process the feed if needed ---------------------------
if not exist "output\state.pkl.gz" (
    echo [2/5] No processed state - streaming the feed ^(4 workers^)...
    cd backend
    "..\.venv\Scripts\python.exe" -m app.pipeline --workers 4
    if errorlevel 1 (
        echo ERROR: pipeline failed.
        cd ..
        pause
        exit /b 1
    )
    cd ..
) else (
    echo [2/5] Processed state found - skipping feed ingest.
)

rem --- 3. Apply the change request if not already -------------
if not exist "output\change_request.json" (
    echo [3/5] Applying change request ^(late rows + 3-interval rule^)...
    cd backend
    "..\.venv\Scripts\python.exe" -m app.pipeline --apply-change-request
    if errorlevel 1 (
        echo WARNING: change-request apply failed - continuing with baseline answers.
    )
    cd ..
) else (
    echo [3/5] Change request already applied.
)

rem --- 4. Build the dashboard if needed ------------------------
if not exist "frontend\dist\index.html" (
    echo [4/5] Building frontend ^(first run only - needs Node.js^)...
    where npm.cmd >nul 2>nul
    if errorlevel 1 (
        echo WARNING: npm not found - dashboard bundle missing. Install Node.js 18+ then re-run.
    ) else (
        pushd frontend
        call npm.cmd install --no-fund --no-audit
        call npm.cmd run build
        popd
    )
) else (
    echo [4/5] Dashboard bundle found.
)

rem --- 5. Start the server -------------------------------------
echo [5/5] Starting API + dashboard at http://127.0.0.1:8010/dashboard/
echo       Press Ctrl+C to stop.
echo.
start "" /b timeout /t 3 /nobreak >nul 2>nul
start "" "http://127.0.0.1:8010/dashboard/"
cd backend
"..\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8010
cd ..

pause
