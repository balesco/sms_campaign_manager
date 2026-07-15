"""
SMS Campaign Manager – Entry Point
"""
import sys
import logging
from pathlib import Path

# Ensure local packages are importable
sys.path.insert(0, str(Path(__file__).parent))

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont

from database.db_manager import init_db
from ui.main_window import MainWindow

# ── Logging ────────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(
            Path.home() / ".sms_campaign_manager" / "app.log",
            encoding="utf-8",
        ),
    ],
)

# Make sure log directory exists
(Path.home() / ".sms_campaign_manager").mkdir(parents=True, exist_ok=True)

logger = logging.getLogger(__name__)


def main() -> int:
    logger.info("Starting SMS Campaign Manager")
    init_db()

    app = QApplication(sys.argv)
    app.setApplicationName("SMS Campaign Manager")
    app.setOrganizationName("SMSManager")

    # Default font
    font = QFont("Segoe UI", 10)
    app.setFont(font)

    window = MainWindow()
    window.show()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
