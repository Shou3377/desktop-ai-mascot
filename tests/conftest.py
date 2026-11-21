import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import Persona  # noqa: E402


@pytest.fixture
def persona():
    return Persona(
        name="テスト",
        system_prompt="あなたはテスト用マスコットです。",
        expressions=("normal", "happy", "sad"),
        default_expression="normal",
        motions=("idle", "nod"),
        default_motion="idle",
        history_turns=10,
    )


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app
