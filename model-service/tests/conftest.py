import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
WORK = Path(tempfile.mkdtemp(prefix="model-tests-"))
os.environ.update(CROP_FILES_DIR=str(WORK / "files"), CROP_MODELS_DIR=str(WORK / "models"), SCAN_DEVICE="cpu")
(WORK / "files").mkdir()
subprocess.run([sys.executable, str(ROOT / "make_test_model.py"), str(WORK / "models")], check=True)
