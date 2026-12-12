"""Paths, model routing and prices. No secrets here: the API key is read from the environment."""

from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT_DIR / "dataset"
RUNS_DIR = ROOT_DIR / "runs"

API_KEY_ENV = "BUYORWAIT_ANTHROPIC_API_KEY"
API_BASE_URL = "https://api.anthropic.com"

MODELS: dict[str, str] = {
    "dev": "claude-haiku-5-5",
    "decider": "claude-sonnet-5-5",
    "evaluator": "claude-opus-5-5",
}

# USD per million tokens: input, output, cache write, cache read
PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-5-5": (4.0, 20.0, 5.0, 0.20),
    "claude-sonnet-5-5": (2.0, 10.0, 2.5, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}
