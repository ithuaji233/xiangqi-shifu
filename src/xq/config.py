"""配置加载：config.example.yaml → config.local.yaml → 环境变量 / .env。"""
from __future__ import annotations

import copy
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_dotenv(path: Path | None = None) -> None:
    path = path or (ROOT / ".env")
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


class Config:
    def __init__(self, data: dict[str, Any]):
        self.data = data

    def get(self, path: str, default: Any = None) -> Any:
        cur: Any = self.data
        for part in path.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def __getitem__(self, path: str) -> Any:
        return self.get(path)

    def resolve(self, rel: str | os.PathLike[str]) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else ROOT / p

    @property
    def root(self) -> Path:
        return ROOT


@lru_cache(maxsize=1)
def get_config() -> Config:
    load_dotenv()
    base_path = ROOT / "config.example.yaml"
    data: dict[str, Any] = yaml.safe_load(base_path.read_text(encoding="utf-8")) if base_path.exists() else {}
    local = ROOT / "config.local.yaml"
    if local.exists():
        data = _deep_merge(data, yaml.safe_load(local.read_text(encoding="utf-8")) or {})
    # 环境变量覆盖关键项
    if os.environ.get("XQ_LLM_BASE_URL"):
        data["llm"]["base_url"] = os.environ["XQ_LLM_BASE_URL"]
    if os.environ.get("XQ_LLM_MODEL"):
        data["llm"]["model"] = os.environ["XQ_LLM_MODEL"]
    return Config(data)


def replay_config() -> Config:
    """离线回放/验收工具用：强制 replay 通道，忽略本地 config.local.yaml 的 http/screencap。"""
    cfg = get_config()
    data = copy.deepcopy(cfg.data)
    data.setdefault("capture", {})["channel"] = "replay"
    return Config(data)


def api_key(cfg: Config | None = None) -> str:
    cfg = cfg or get_config()
    env_name = cfg.get("llm.api_key_env", "XQ_API_KEY")
    return os.environ.get(env_name, "")
