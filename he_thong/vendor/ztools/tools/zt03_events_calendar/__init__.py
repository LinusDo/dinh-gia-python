"""ZT-03 events_calendar: corporate events and dividend calendar from the bundle (tool-specs/ZT-03-events-calendar).
`python3 -m ztools events_calendar --in in.json --out out.json`; writes <workdir>/llm/events.json. README.md beside it."""
from ...core import ToolSpec
from .tool import TOOL_NAME, TOOL_VERSION, build_document, input_artifacts, parse_input, run

SPEC = ToolSpec(name=TOOL_NAME, version=TOOL_VERSION, summary="corporate events and dividend calendar from the bundle (ZT-03)",
                run=run)

__all__ = ["SPEC", "build_document", "input_artifacts", "parse_input", "run"]
