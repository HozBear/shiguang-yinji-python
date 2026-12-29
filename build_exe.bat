@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo [1/3] 安装依赖...
if exist "third_party\wheels" (
  echo     使用 third_party\wheels 离线安装
  python -m pip install --no-index --find-links "third_party\wheels" -r requirements.txt pyinstaller
) else (
  echo     未找到离线 wheels，改为联网安装
  python -m pip install --upgrade pip
  python -m pip install -r requirements.txt pyinstaller
)
if errorlevel 1 goto error

echo [2/3] 打包 EXE...
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name 时光印记 ^
  --icon icon.ico ^
  --add-data "icon.ico;." ^
  --add-data "third_party/exiftool;exiftool" ^
  --collect-all tkinterdnd2 ^
  --collect-all rapidocr_onnxruntime ^
  --collect-all onnxruntime ^
  --collect-all pillow_heif ^
  media_date_fixer.py
if errorlevel 1 goto error

echo [3/3] 完成：dist\时光印记.exe
pause
exit /b 0

:error
echo 构建失败，请检查上面的错误信息。
pause
exit /b 1
