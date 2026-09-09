@echo off
setlocal

:: Determine correct Python binary (prefer python_env with Pascal CUDA fix, then py -3.11, then system python)
set "SCRIPT_DIR=%~dp0"
set "ROOT_DIR=%SCRIPT_DIR%.."

if exist "%ROOT_DIR%\python_env\python.exe" (
    set "PYTHON_EXE=%ROOT_DIR%\python_env\python.exe"
) else if exist "%SCRIPT_DIR%python_env\python.exe" (
    set "PYTHON_EXE=%SCRIPT_DIR%python_env\python.exe"
) else (
    where py >nul 2>nul
    if %ERRORLEVEL% equ 0 (
        set "PYTHON_EXE=py -3.11"
    ) else (
        set "PYTHON_EXE=python"
    )
)

%PYTHON_EXE% "%SCRIPT_DIR%pdf_to_epub.py" %*
endlocal
