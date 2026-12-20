#!/usr/bin/env python3
"""在 listening-homework venv 中执行 mlx_whisper 转写，输出纯文本。"""

from __future__ import annotations

import argparse
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="Transcribe one audio file with mlx_whisper")
    parser.add_argument("audio")
    parser.add_argument("--model", default="mlx-community/whisper-large-v3-turbo")
    parser.add_argument("--lang", default="en")
    args = parser.parse_args()
    try:
        import mlx_whisper
    except ImportError as exc:
        sys.stderr.write(f"mlx_whisper 未安装: {exc}\n")
        return 2
    result = mlx_whisper.transcribe(
        args.audio,
        path_or_hf_repo=args.model,
        language=None if args.lang == "auto" else args.lang,
        condition_on_previous_text=False,
    )
    sys.stdout.write((result.get("text") or "").strip() + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
