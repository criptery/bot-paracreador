"""Local CLI wrapper for backward compatibility with `python generador.py <tema>`."""

from __future__ import annotations

import asyncio
import sys

from src.config import load_config
from src.pipeline_generate import run_generation


def main() -> None:
    if len(sys.argv) > 1:
        topic = " ".join(sys.argv[1:]).strip()
    else:
        try:
            topic = input(
                "\n👻 Ingresa el tema para tu video retro pixel art (<=3 min Shorts):\n> "
            ).strip()
        except EOFError:
            topic = ""
    if not topic:
        topic = "El caso poltergeist de Enfield en Londres"

    config = load_config()
    asyncio.run(run_generation(topic, config))


if __name__ == "__main__":
    main()
