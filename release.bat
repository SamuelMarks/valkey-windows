@echo off
setlocal enabledelayedexpansion

:: ============================================================================
:: release.bat - Automated Out-of-Tree Native MSVC Build, Package & Release
::
:: Builds upstream Valkey out-of-tree via CMake FetchContent and cdd-c-transform
:: without modifying the pristine upstream Valkey checkout.
::
:: Usage:
::   release.bat <tag_or_branch> [--local-only] [--hash <git_hash>]
:: ============================================================================

if "%~1"=="" (
    echo Usage: %0 ^<tag_or_branch^> [--local-only] [--hash ^<git_hash^>]
    exit /b 1
)

set LOCAL_ONLY=0
set VALKEY_REF=
set VALKEY_HASH=

:parse_args
if "%~1"=="" goto validate_args
if /i "%~1"=="--local-only" (
    set LOCAL_ONLY=1
    shift
    goto parse_args
)
if /i "%~1"=="--hash" (
    set VALKEY_HASH=%~2
    shift
    shift
    goto parse_args
)
if "!VALKEY_REF!"=="" (
    set VALKEY_REF=%~1
)
shift
goto parse_args

:validate_args
if "!VALKEY_REF!"=="" (
    echo Usage: %0 ^<tag_or_branch^> [--local-only] [--hash ^<git_hash^>]
    exit /b 1
)

set BUILD_DIR=build_msvc2026
set REPO_DIR=%~dp0

if "!VALKEY_HASH!"=="" (
    set CLONE_REF=!VALKEY_REF!
) else (
    set CLONE_REF=!VALKEY_HASH!
)

echo ==============================================
echo 0. Fetching Valkey at !CLONE_REF!
echo ==============================================

if exist valkey (
    echo Removing existing valkey directory...
    rmdir /s /q valkey
)

git clone --branch !CLONE_REF! https://github.com/valkey-io/valkey.git valkey
if errorlevel 1 (
    echo Failed to clone Valkey at !CLONE_REF!. Trying full fetch and checkout...
    git clone https://github.com/valkey-io/valkey.git valkey
    cd valkey
    git checkout !CLONE_REF!
    if errorlevel 1 (
        echo Failed to checkout !CLONE_REF!
        exit /b 1
    )
    cd ..
)

echo ==============================================
echo 1. Configuring and Building Out-of-Tree with MSVC
echo ==============================================

if not exist "%BUILD_DIR%" mkdir "%BUILD_DIR%"

echo Downloading WinSW for Windows Service support...
powershell -Command "Invoke-WebRequest -Uri 'https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe' -OutFile '%BUILD_DIR%\valkey-service.exe'"

echo Configuring out-of-tree CMake...
cmake -S . -B %BUILD_DIR% -DBUILD_TESTING=ON
if errorlevel 1 (
    echo CMake configuration failed
    exit /b 1
)

echo Building Valkey...
cmake --build %BUILD_DIR% --config Release -j4
if errorlevel 1 (
    echo Build failed
    exit /b 1
)

echo ==============================================
echo 2. Running CTest & Upstream Immutability Verification
echo ==============================================
ctest --test-dir %BUILD_DIR% -C Release --output-on-failure
if errorlevel 1 (
    echo CTest suite failed!
    exit /b 1
)

echo Packaging with CPack...
cpack --config %BUILD_DIR%\CPackConfig.cmake -C Release -B %BUILD_DIR%
if errorlevel 1 (
    echo Packaging failed
    exit /b 1
)

if "!LOCAL_ONLY!"=="1" (
    echo.
    echo ==============================================
    echo Skipping Git Tag and GitHub Release [--local-only]
    echo ==============================================
    echo Done!
    exit /b 0
)

echo ==============================================
echo 3. Pushing Git Tag
echo ==============================================
set TAG_NAME=%VALKEY_REF%

echo Deleting old tag if exists...
git tag -d %TAG_NAME% 2>nul
git push origin :refs/tags/%TAG_NAME% 2>nul
gh release delete %TAG_NAME% -y --cleanup-tag 2>nul

echo Creating new tag %TAG_NAME%...
git tag %TAG_NAME%
git push origin %TAG_NAME%

echo ==============================================
echo 4. Creating GitHub Release
echo ==============================================
echo Uploading artifacts...
gh release create %TAG_NAME% %BUILD_DIR%\Valkey-*.msi %BUILD_DIR%\Valkey-*.exe %BUILD_DIR%\Valkey-*.zip %BUILD_DIR%\bin\Release\*.exe --title "Valkey %VALKEY_REF% for Windows" --notes "Out-of-tree native Windows builds for Valkey %VALKEY_REF%"
if errorlevel 1 (
    echo Failed to create GitHub release!
    exit /b 1
)

echo Done!
