"""Configuration loader: merges `config/yello.yaml` with environment variables.

Env wins over yaml when set. Both are validated via pydantic v2.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class FeesCfg(BaseModel):
    taker_bps: float = 0
    maker_bps: float = 0


class VenueCfg(BaseModel):
    enabled: bool = True
    kind: Literal["crypto_spot", "prediction_binary"]
    fees: FeesCfg = FeesCfg()
    ws_public: str | None = None
    host: str | None = None
    env: str | None = None
    host_demo: str | None = None
    host_prod: str | None = None


class LegCfg(BaseModel):
    venue: str
    market: str


class PairCfg(BaseModel):
    id: str
    kind: Literal["crypto_x", "predmkt_yes_no", "predmkt_same_side"]
    legs: list[LegCfg]


class RiskCfg(BaseModel):
    max_notional_per_trade_usd: float = 500
    max_open_positions_per_venue: int = 10
    max_gross_exposure_usd: float = 2500
    daily_loss_limit_usd: float = 100
    min_net_edge_bps_crypto: float = 5
    min_net_edge_usd_prediction: float = 0.01
    per_pair_cooldown_seconds: float = 2


class ExecutionCfg(BaseModel):
    book_latency_ms: int = 150
    taker_only: bool = True
    walk_fraction_cap: float = 0.25


class StorageCfg(BaseModel):
    db_path: str = "data/yello.db"


class LoggingCfg(BaseModel):
    level: str = "INFO"
    json_file: str | None = None


class YelloConfig(BaseModel):
    venues: dict[str, VenueCfg] = Field(default_factory=dict)
    pairs: list[PairCfg] = Field(default_factory=list)
    risk: RiskCfg = RiskCfg()
    execution: ExecutionCfg = ExecutionCfg()
    storage: StorageCfg = StorageCfg()
    logging: LoggingCfg = LoggingCfg()


class EnvSettings(BaseSettings):
    """Secrets from .env / environment."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    binance_api_key: str | None = None
    binance_api_secret: str | None = None
    coinbase_api_key: str | None = None
    coinbase_api_secret: str | None = None
    kalshi_env: str = "demo"
    kalshi_key_id: str | None = None
    kalshi_private_key_path: str | None = None
    polymarket_host: str = "https://clob.polymarket.com"
    yello_config: str = "config/yello.yaml"


def load_yaml(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        return {}
    with p.open("r") as f:
        return yaml.safe_load(f) or {}


def load_config(path: str | Path | None = None) -> tuple[YelloConfig, EnvSettings]:
    env = EnvSettings()
    cfg_path = path or env.yello_config or os.environ.get("YELLO_CONFIG") or "config/yello.yaml"
    raw = load_yaml(cfg_path)
    cfg = YelloConfig.model_validate(raw)
    return cfg, env
