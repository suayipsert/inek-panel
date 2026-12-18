# Tezel Çiftliği girişi: aynı paneli çalıştırır (Streamlit aynı dosyadan ikinci uygulamaya izin vermez).
import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).with_name("app.py")), run_name="__main__")
