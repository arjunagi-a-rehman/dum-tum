import os
import select
import sys
import termios

from .text import safe_terminal_text

CANCEL_KEYS = (b"n", b"\x03", b"\x04")
BURST_GAP = 0.05
QUIET_GAP = 0.5


def _drain(fd: int, gap: float) -> tuple:
    found = False
    while select.select([fd], [], [], gap)[0]:
        chunk = os.read(fd, 4096)
        if not chunk or b"\x03" in chunk or b"\x04" in chunk:
            return True, True
        found = True
    return found, False


def _read_choice(fd: int, accepted: set) -> bytes:
    while True:
        first = os.read(fd, 1).lower().replace(b"\r", b"\n")
        if not first or first in CANCEL_KEYS:
            return b""
        more, cancelled = _drain(fd, BURST_GAP)
        if cancelled or (first == b"\x1b" and not more):
            return b""
        if first in accepted and not more:
            return first
        if _drain(fd, QUIET_GAP)[1]:
            return b""


def cmd_tty_choice(keys: str = "") -> None:
    message = safe_terminal_text(sys.stdin.read())
    accepted = {key.encode() for key in keys or "\nye"}
    fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    original = termios.tcgetattr(fd)
    try:
        settings = termios.tcgetattr(fd)
        settings[0] &= ~termios.IXON
        settings[3] &= ~(termios.ICANON | termios.ECHO | termios.ISIG | termios.IEXTEN)
        settings[6][termios.VMIN] = 1
        settings[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSAFLUSH, settings)
        os.write(fd, b"\x1b[0m" + message.encode())
        choice = _read_choice(fd, accepted)
        if not choice:
            os.write(fd, b"\ncancelled\n")
            raise SystemExit(1)
        os.write(fd, b"\n")
        sys.stdout.write("enter" if keys and choice == b"\n" else choice.decode())
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, original)
        os.close(fd)
