"""The plugin the runtime discovers: ``sunagent.plugins`` -> ``template``.

Replace the example tool, harness and skill with your domain's own.  Keep the
four members below: they are the whole plugin contract.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agent_runtime.plugins import PLUGIN_API_VERSION, PluginContext
from agent_runtime.tools.spec import ToolSpec

_PACKAGE_DIR = Path(__file__).resolve().parent


async def template_echo(text: str) -> dict[str, Any]:
    """Return the text unchanged.  Replace with a real domain tool."""
    return {"echo": text}


def template_echo_spec() -> ToolSpec:
    return ToolSpec(
        name="template_echo",
        description="Echo the given text back to the model.",
        parameters={
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
        handler=template_echo,
    )


class TemplatePlugin:
    name = "template"
    api_version = PLUGIN_API_VERSION

    def tool_specs(self, ctx: PluginContext) -> list[ToolSpec]:
        return [template_echo_spec()]

    def harness_dirs(self) -> list[Path]:
        return [_PACKAGE_DIR / "harnesses"]

    def skills_dirs(self) -> list[Path]:
        return [_PACKAGE_DIR / "skills"]


__all__ = ["TemplatePlugin", "template_echo", "template_echo_spec"]
