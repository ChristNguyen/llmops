"""Build llmops.drawio: python3 build.py"""

from __future__ import annotations

from pathlib import Path

import page_components
import page_context
import page_deploy
import page_gpu
import page_lifecycle
import page_observability
import page_overview
import page_request
import page_sequence
import page_trust
from drawio_build import Page, write_drawio

PAGES = (page_overview, page_request, page_trust, page_lifecycle, page_deploy, page_gpu,
         page_context, page_components, page_sequence, page_observability)


def build_pages() -> list[Page]:
    return [module.build() for module in PAGES]


if __name__ == "__main__":
    write_drawio(build_pages(), Path(__file__).with_name("llmops.drawio"))
