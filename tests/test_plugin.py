from agent_runtime.harness import resolve_harness
from agent_runtime.plugins import PLUGIN_API_VERSION, PluginContext

from sunagent_plugin_template.plugin import TemplatePlugin


def test_the_plugin_speaks_the_current_api_version() -> None:
    assert TemplatePlugin.api_version == PLUGIN_API_VERSION
    assert TemplatePlugin.name == "template"


def test_it_contributes_the_example_tool() -> None:
    specs = TemplatePlugin().tool_specs(PluginContext())
    assert [spec.name for spec in specs] == ["template_echo"]


def test_its_harness_and_skill_directories_exist() -> None:
    plugin = TemplatePlugin()
    harness_dirs = plugin.harness_dirs()
    skills_dirs = plugin.skills_dirs()

    assert (harness_dirs[0] / "template-v1.yaml").is_file()
    assert (skills_dirs[0] / "example" / "SKILL.md").is_file()


def test_the_harness_resolves_through_the_plugin() -> None:
    spec = resolve_harness("template-v1",
                           extra_dirs=TemplatePlugin().harness_dirs())
    assert spec.id == "template-v1"
