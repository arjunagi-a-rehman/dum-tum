import os
import select
import sys
import termios

from .text import safe_terminal_text

CANCEL_KEYS = (b"n", b"\x03", b"\x04")
BURST_GAP = 0.05
QUIET_GAP = 0.5


def _read_burst(fd: int, gap: float) -> bytes:
    data = b""
    while select.select([fd], [], [], gap)[0]:
        chunk = os.read(fd, 64)
        data += chunk
        if not chunk or b"\x03" in chunk:
            break
    return data


def _read_choice(fd: int, accepted: set) -> bytes:
    while True:
        first = os.read(fd, 1).lower().replace(b"\r", b"\n")
        if not first or first in CANCEL_KEYS:
            return b""
        rest = _read_burst(fd, BURST_GAP)
        if not rest and first == b"\x1b":
            return b""
        if not rest and first in accepted:
            return first
        if b"\x03" in rest or b"\x03" in _read_burst(fd, QUIET_GAP):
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
