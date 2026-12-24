#!/usr/bin/env python3
"""fixit AI helpers.

Usage:
    fixit-ai.py extract KIND    # stdin: provider output -> one command on stdout
    fixit-ai.py provider-error KIND # stdin: failed provider output -> its structured error on stderr
    fixit-ai.py secrets-detect  # stdin: text -> exit 0 when a known secret shape is found
    fixit-ai.py secrets-redact  # stdin: text -> redacted text on stdout
    fixit-ai.py timeout SECS CMD [ARG ...] # supervise a command and its process group
    fixit-ai.py claude-timeout SECS CMD [ARG ...] # timeout, plus one retry without a retired --model
    fixit-ai.py antigravity-request DIR OWNER SECS CMD [ARG ...] # reuse a session worker
    fixit-ai.py antigravity-stop DIR # stop a session worker and remove its directory
    fixit-ai.py body-openrouter # env FX_SYS, FX_USER, FX_MODEL -> OpenRouter JSON body
    fixit-ai.py body-openai     # env FX_SYS, FX_USER, FX_MODEL -> OpenAI JSON body
    fixit-ai.py body-anthropic  # env FX_SYS, FX_USER, FX_MODEL -> Anthropic messages JSON body
    fixit-ai.py body-gemini     # env FX_SYS, FX_USER -> Gemini generateContent JSON body
    fixit-ai.py body-antigravity # stdin prompt -> Antigravity stream-json user event
    fixit-ai.py rc-value NAME PATH # safely read an exported value from the dum-tum rc block
    fixit-ai.py proj            # print compact project hints for cwd (scripts, targets, markers)
    fixit-ai.py repair-line ... # stdin failed line -> span-preserving filename repair

Implementation lives in the fixit_ai package next to this file.
"""

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fixit_ai import *  # noqa: E402,F401,F403
from fixit_ai import main  # noqa: E402


if __name__ == "__main__":
    main()
