"""Versioned prompts kept in Git: ``prompts/<name>/<version>.yaml``.

A prompt version is immutable by convention: change the text by adding a new
file, so an evaluation result always refers to exactly one wording.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from string import Template

import yaml


class PromptError(ValueError):
    """A prompt file is missing, malformed or rendered with missing variables."""


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    system: str
    template: str

    def messages(self, variables: Mapping[str, str]) -> list[dict[str, str]]:
        """Chat messages for this prompt; every ``$variable`` must be supplied."""
        try:
            user = Template(self.template).substitute(variables)
        except (KeyError, ValueError) as exc:
            raise PromptError(f"{self.name}@{self.version}: unfilled variable {exc}") from exc
        return [{"role": "system", "content": self.system}, {"role": "user", "content": user}]


def load_prompt(root: Path, reference: str) -> Prompt:
    """Load ``name@version`` from the prompt directory ``root``."""
    name, separator, version = reference.partition("@")
    if not (name and separator and version):
        raise PromptError(f"prompt reference must be name@version, got {reference!r}")
    path = root / name / f"{version}.yaml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return Prompt(name, version, str(raw["system"]).strip(), str(raw["template"]).strip())
    except (OSError, yaml.YAMLError, KeyError, TypeError) as exc:
        raise PromptError(f"cannot load prompt {reference} from {path}: {exc}") from exc
