"""ZT-24 ta_score: technical score v3 (1 month and 3 months), zones, reward / risk, five levels, S4 (the owner's scoring document).
Provisional id and name; data only, no presentation."""
from ...core import ToolSpec
from .tool import TOOL_NAME, TOOL_VERSION, build, run

SPEC = ToolSpec(name=TOOL_NAME, version=TOOL_VERSION,
                summary="technical score v3: 1m / 3m scores, zones, R:R, levels, S4 (ZT-24, provisional id)", run=run)

__all__ = ["SPEC", "build", "run"]
