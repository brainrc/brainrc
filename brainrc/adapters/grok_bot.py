"""Grok Bot: skills only, in ~/agent-data/workflows. It has no instructions file, agents folder,
MCP config, or command-hook contract that brainrc can write."""
from __future__ import annotations

from .base import Adapter


class GrokBot(Adapter):
    name = "grok-bot"
    label = "Grok Bot"
