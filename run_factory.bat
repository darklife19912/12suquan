@echo off
cd /d "%~dp0"
python -c "import customtkinter" 2>nul || pip install -r requirements.txt
python -m studio_v2.pipeline_bridge
pause
