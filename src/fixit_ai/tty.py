import os
import sys
import termios

from .text import safe_terminal_text

def cmd_tty_choice() -> None:
    message = safe_terminal_text(sys.stdin.read())
    fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    original = termios.tcgetattr(fd)
    try:
        settings = termios.tcgetattr(fd)
        settings[3] &= ~(termios.ICANON | termios.ECHO)
        settings[6][termios.VMIN] = 1
        settings[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSAFLUSH, settings)
        os.write(fd, b"\x1b[0m" + message.encode())
        choice = os.read(fd, 1)
        os.write(fd, b"\n")
        if not choice:
            raise SystemExit(1)
        sys.stdout.write(choice.decode(errors="replace"))
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, original)
        os.close(fd)
