import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QUANTDESK_HOME", tempfile.mkdtemp(prefix="quantdesk_test_"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
