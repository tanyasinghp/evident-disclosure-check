"""Typed loader for config.yaml."""

from pathlib import Path

import yaml
from pydantic import BaseModel

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = REPO_ROOT / "config.yaml"


class LLMConfig(BaseModel):
    host: str
    model: str
    temperature: float
    num_ctx: int
    num_predict: int | None = None
    timeout_s: float
    max_retries: int


class EvalConfig(BaseModel):
    k_runs: int
    split: str


class IngestConfig(BaseModel):
    min_alnum_per_page: int
    min_ocr_mean_conf: float


class MiniConfig(BaseModel):
    k_runs: int
    temperatures: list[float]


class KnowledgeConfig(BaseModel):
    lab_thresholds: str
    unit_conversions: str
    drug_condition_map: str


class PathsConfig(BaseModel):
    runs_dir: str
    reports_dir: str


class Config(BaseModel):
    seed: int
    llm: LLMConfig
    eval: EvalConfig
    ingest: IngestConfig
    mini: MiniConfig
    knowledge: KnowledgeConfig
    paths: PathsConfig


def load_config(path: Path | str = DEFAULT_CONFIG_PATH) -> Config:
    with open(path) as f:
        return Config.model_validate(yaml.safe_load(f))
