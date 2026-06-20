@echo off
REM LectureRAG — Windows setup script
REM Run this from D:\ClaudeWorkspace\lecturerag\
REM Requires: Python 3.11-3.13 recommended (3.14 works with these requirements)
REM           ffmpeg on PATH (see step 1 below)

echo.
echo ============================================================
echo  LectureRAG Windows Setup
echo ============================================================
echo.

REM Step 1: Check ffmpeg
where ffmpeg >nul 2>&1
if %errorlevel% neq 0 (
    echo [!] ffmpeg not found. Install it first:
    echo     winget install Gyan.FFmpeg
    echo     ^(or download from https://www.gyan.dev/ffmpeg/builds/^)
    echo     Then restart this terminal and run setup again.
    pause
    exit /b 1
)
echo [OK] ffmpeg found

REM Step 2: Fix pkg_resources issue on Python 3.14
echo.
echo [1/4] Installing setuptools (fixes pkg_resources on Python 3.14)...
python.exe -m pip install --upgrade setuptools pip --quiet

REM Step 3: Install build tools
echo [2/4] Installing build tools...
python.exe -m pip install wheel --quiet

REM Step 4: Install project requirements
echo [3/4] Installing project dependencies...
python.exe -m pip install -r requirements.txt

REM Step 5: Verify
echo [4/4] Verifying install...
python.exe -c "import fastapi, google.generativeai, chromadb, faster_whisper, sentence_transformers, cv2; print('[OK] All core packages imported successfully')"
if %errorlevel% neq 0 (
    echo [!] Some packages failed to import. Check errors above.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo  Setup complete!
echo.
echo  Next steps:
echo    1. Edit .env and set GEMINI_API_KEY=AIza... ^(free tier: aistudio.google.com/apikey^)
echo       ^(or set LLM_PROVIDER=anthropic and ANTHROPIC_API_KEY=sk-ant-... if you have a Claude key^)
echo    2. Run: uvicorn backend.main:app --reload --port 8000
echo    3. Open: http://localhost:8000
echo ============================================================
echo.
pause
