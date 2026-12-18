"""ZT-04 share_basis: share-count events and the share basis of per-share values (tool-specs/ZT-04-share-basis).
`python3 -m ztools share_basis --in in.json --out out.json`; writes <workdir>/share_basis.json. README.md beside it."""
from ...core import ToolSpec
from .tool import TOOL_NAME, TOOL_VERSION, as_count, input_artifacts, parse_input, post_value, run

SPEC = ToolSpec(name=TOOL_NAME, version=TOOL_VERSION,
                summary="share-count events and the share basis of per-share values (ZT-04)", run=run)

__all__ = ["SPEC", "as_count", "input_artifacts", "parse_input", "post_value", "run"]
