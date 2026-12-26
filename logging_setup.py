import logging
import os
import sys
from logging.handlers import RotatingFileHandler

from config import LOG_FILE


class ColorFormatter(logging.Formatter):
    """Цвета в консоли:
       ADMIN   → ярко-белый
       CLIENT  → ярко-голубой
       WARNING → жёлтый
       ERROR   → красный
    """
    RESET = "\033[0m"
    ADMIN_COLOR = "\033[1;97m"     # bright white
    CLIENT_COLOR = "\033[1;96m"    # bright cyan
    WARNING_COLOR = "\033[93m"
    ERROR_COLOR = "\033[91m"

    def format(self, record):
        msg = super().format(record)
        # Ошибки и предупреждения — всегда по уровню
        if record.levelno >= logging.ERROR:
            return f"{self.ERROR_COLOR}{msg}{self.RESET}"
        if record.levelno == logging.WARNING:
            return f"{self.WARNING_COLOR}{msg}{self.RESET}"
        # INFO — если размечен log_role, красим по роли
        role = getattr(record, "log_role", None)
        if role == "admin":
            return f"{self.ADMIN_COLOR}{msg}{self.RESET}"
        if role == "client":
            return f"{self.CLIENT_COLOR}{msg}{self.RESET}"
        return msg


def _enable_windows_ansi():
    """Включает поддержку ANSI-цветов в cmd.exe."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        # STD_OUTPUT_HANDLE = -11
        h = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(h, ctypes.byref(mode)):
            # ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
            kernel32.SetConsoleMode(h, mode.value | 0x0004)
    except Exception:
        pass


def setup_logging():
    _enable_windows_ansi()

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for h in list(root.handlers):
        root.removeHandler(h)

    fmt = "%(asctime)s - %(levelname)s - %(message)s"
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(ColorFormatter(fmt, datefmt="%H:%M:%S"))
    root.addHandler(console)

    log_dir = os.path.dirname(LOG_FILE)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)
    try:
        # В файл — без цвета
        fh = RotatingFileHandler(LOG_FILE, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(logging.Formatter(fmt))
        root.addHandler(fh)
    except Exception:
        pass

    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(logging.WARNING)
    logging.getLogger("apscheduler").setLevel(logging.WARNING)
    return root