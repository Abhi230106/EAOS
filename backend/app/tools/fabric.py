from typing import Any

from app.tools.file_tool import FileTool
from app.tools.python_calc import PythonCalculationTool
from app.tools.stats_tool import StatsTool
from app.tools.sre_tool import SRETool
from app.tools.delivery_tool import DeliveryTool
from app.tools.security_tool import SecurityTool
from app.tools.finops_tool import FinOpsTool


class ToolFabric:
    """Name -> tool object registry. Agents reach tools through ``TaskContext.tools`` (v1),
    which only allows the agent's ``permitted_tools``."""

    def __init__(self):
        self.calc_tool = PythonCalculationTool()
        self.file_tool = FileTool()
        self._tools: dict[str, Any] = {
            "file_tool": self.file_tool,
            "python_calc": self.calc_tool,
            "stats_tool": StatsTool(),
            "sre_tool": SRETool(),
            "delivery_tool": DeliveryTool(),
            "security_tool": SecurityTool(),
            "finops_tool": FinOpsTool(),
        }

    def available_tools(self) -> list[str]:
        """Names of the tools this fabric can dispatch to (used by agent health checks)."""
        return sorted(self._tools)

    def execute_tool(self, tool_name: str, method_name: str, **kwargs) -> Any:
        tool = self._tools.get(tool_name)
        if tool is None:
            raise ValueError(f"Tool {tool_name} is not registered in ToolFabric")
        method = getattr(tool, method_name, None)
        if method is None or method_name.startswith("_"):
            raise ValueError(f"Method {method_name} not found on {tool_name}")
        return method(**kwargs)


# Global ToolFabric instance
tool_fabric = ToolFabric()
