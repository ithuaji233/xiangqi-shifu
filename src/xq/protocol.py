"""数据契约（pydantic v2 强校验）：识别结果、引擎输出、逻辑链、事实包、WS 信封。

R4：所有模型严禁出现图像/截图/像素/缩略图字段（静态检查见 tools/check_r4.py）。
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Verdict = Literal["confirmed", "refuted", "inconclusive", "aborted", "unsupported"]


class RecognitionResult(BaseModel):
    profile_id: str = ""
    fen: str
    board_fen: str = ""
    side: str = "w"
    side_known: bool = False
    confidence: float = 1.0
    low_conf_cells: list[dict[str, Any]] = Field(default_factory=list)
    problems: list[dict[str, Any]] = Field(default_factory=list)
    valid: bool = True
    pieces: int = 0
    ply: int = 0
    countdown: str | None = None
    method: str = ""


class EngineInfo(BaseModel):
    multipv: int = 1
    depth: int = 0
    seldepth: int | None = None
    score_type: str | None = None
    score_red: int | None = None
    wdl_red: dict[str, int] | None = None
    bound: str | None = None
    inexact: bool = False
    reused: bool = False
    pv: list[str] = Field(default_factory=list)
    nps: int | None = None
    nodes: int | None = None
    time_ms: int | None = None


class ChainStep(BaseModel):
    id: str
    probe: str
    title: str
    hypothesis: str
    commands: list[str] = Field(default_factory=list)
    measurement: dict[str, Any] = Field(default_factory=dict)
    verdict: Verdict = "inconclusive"
    conclusion: str = ""
    is_counterfactual: bool = False
    counterfactual_caption: str | None = None
    probe_fen: str | None = None
    elapsed_ms: int = 0
    caveats: list[str] = Field(default_factory=list)
    inexact: bool = False


class ChainProbeConfig(BaseModel):
    threads: int = 1
    hash_mb: int = 256
    deterministic: bool = True


class ChainBudget(BaseModel):
    limit_ms: int = 2500
    used_ms: int = 0


class ChainSkipped(BaseModel):
    probe: str
    reason: str


class ChainConsistencyCheck(BaseModel):
    rule: str
    result: str
    note: str = ""


class Chain(BaseModel):
    chain_version: str = "1.0"
    engine_version: str = ""
    probe_config: ChainProbeConfig = Field(default_factory=ChainProbeConfig)
    budget: ChainBudget = Field(default_factory=ChainBudget)
    steps: list[ChainStep] = Field(default_factory=list)
    skipped: list[ChainSkipped] = Field(default_factory=list)
    consistency_checks: list[ChainConsistencyCheck] = Field(default_factory=list)
    errors: list[dict[str, str]] = Field(default_factory=list)


class FactsMeta(BaseModel):
    engine: str = ""
    depth: int = 0
    movetime_ms: int = 5000
    multipv: int = 3
    history_known: bool = False
    difficulty: str = "beginner"
    my_side: str = "w"
    side_to_move: str = "w"
    phase: str = "opening"
    ply: int = 0
    probe_threads: int = 1
    capabilities_version: str = ""


class HangingPiece(BaseModel):
    square: str
    piece: str
    piece_cn: str = ""
    value: int = 0
    defended: bool = False
    attackers: list[str] = Field(default_factory=list)


class HangingFacts(BaseModel):
    mine: list[HangingPiece] = Field(default_factory=list)
    opponent: list[HangingPiece] = Field(default_factory=list)


class PositionFacts(BaseModel):
    fen: str
    ascii: str = ""
    material: dict[str, dict[str, int]] = Field(default_factory=lambda: {"red": {}, "black": {}})
    i_am_in_check: bool = False
    checkers: list[str] = Field(default_factory=list)
    hanging: HangingFacts = Field(default_factory=HangingFacts)


class OpponentLastMove(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    iccs: str = ""
    cn: str = ""
    piece: str = ""
    from_sq: str = Field(default="", alias="from")
    to: str = ""
    captured: str | None = None
    gives_check: bool = False
    resolves_check: bool = False
    attacks_my_pieces: list[str] = Field(default_factory=list)
    is_trade_offer: bool = False
    engine_best_at_that_time: dict[str, Any] | None = None
    cp_loss: int | None = None
    quality: str | None = None
    quality_step: str | None = None


class ThreatProbe(BaseModel):
    status: str = "skipped"
    step: str | None = None
    iccs: str | None = None
    cn: str | None = None
    score_red: int | None = None
    mate: int | None = None
    pv: list[str] = Field(default_factory=list)
    threat_labels: list[str] = Field(default_factory=list)


class ReplyPV(BaseModel):
    iccs: str
    cn: str = ""


class OurReply(BaseModel):
    rank: int
    iccs: str
    cn: str
    score_red: int | None = None
    wdl_red: dict[str, int] | None = None
    mate: int | None = None
    depth: int = 0
    bound: str | None = None
    inexact: bool = False
    shallow_red: int | None = None
    shallow_deep_delta: int | None = None
    pv: list[ReplyPV] = Field(default_factory=list)
    labels: list[str] = Field(default_factory=list)
    label_evidence: list[str] = Field(default_factory=list)
    chain_steps: list[str] = Field(default_factory=list)


class IntentCandidate(BaseModel):
    id: str
    confidence: str = "medium"
    evidence: list[str] = Field(default_factory=list)
    supporting_steps: list[str] = Field(default_factory=list)


class MoveWhitelist(BaseModel):
    iccs: list[str] = Field(default_factory=list)
    cn: list[str] = Field(default_factory=list)


class FactsPack(BaseModel):
    schema_version: str = "3.0"
    meta: FactsMeta
    position: PositionFacts
    opponent_last_move: OpponentLastMove | None = None
    threat_probe: ThreatProbe | None = None
    our_replies: list[OurReply] = Field(default_factory=list)
    intent_candidates: list[IntentCandidate] = Field(default_factory=list)
    move_whitelist: MoveWhitelist = Field(default_factory=MoveWhitelist)
    number_whitelist: list[int | float] = Field(default_factory=list)
    glossary_needed: list[str] = Field(default_factory=list)


class WSEvent(BaseModel):
    type: str
    seq: int
    ts: float
    payload: dict[str, Any] = Field(default_factory=dict)
