@echo off
cd /d "%~dp0"
echo Memeriksa PyInstaller...
pip install pyinstaller --quiet
echo Membangun PhotoBoxStudio.exe (--onedir --windowed)...
pyinstaller --noconfirm --onedir --windowed --name PhotoBoxStudio app.py
echo Menyalin folder config, assets, dan frontend...
xcopy /E /I /Y config dist\PhotoBoxStudio\config
xcopy /E /I /Y assets dist\PhotoBoxStudio\assets
xcopy /E /I /Y frontend dist\PhotoBoxStudio\frontend
echo Selesai! Jalankan: dist\PhotoBoxStudio\PhotoBoxStudio.exe --desktop
pause
