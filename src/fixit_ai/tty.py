import os
import select
import sys
import termios

from .text import safe_terminal_text

CANCEL_KEYS = (b"n", b"\x03", b"\x04", b"\x1b")


def _pending(fd: int) -> bool:
    return bool(select.select([fd], [], [], 0.05)[0])


def _read_key(fd: int) -> bytes:
    key = os.read(fd, 1)
    if key != b"\x1b" or not _pending(fd):
        return key
    if os.read(fd, 1) in (b"[", b"O"):
        while _pending(fd):
            if b"@" <= os.read(fd, 1) <= b"~":
                break
    return b"ignored"


def cmd_tty_choice(keys: str) -> None:
    message = safe_terminal_text(sys.stdin.read())
    accepted = {key.encode() for key in keys}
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
        while True:
            choice = _read_key(fd).lower().replace(b"\r", b"\n")
            if not choice or choice in CANCEL_KEYS:
                os.write(fd, b"\ncancelled\n")
                raise SystemExit(1)
            if choice in accepted:
                break
        os.write(fd, b"\n")
        sys.stdout.write(choice.decode())
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, original)
        os.close(fd)
