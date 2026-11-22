from typing import Any, Dict
from app.tools.python_calc import PythonCalculationTool
from app.tools.file_tool import FileTool

class ToolFabric:
    def __init__(self):
        self.calc_tool = PythonCalculationTool()
        self.file_tool = FileTool()

    def available_tools(self) -> list[str]:
        """Names of the tools this fabric can dispatch to (used by agent health checks)."""
        return ["file_tool", "python_calc"]

    def execute_tool(self, tool_name: str, method_name: str, **kwargs) -> Any:
        if tool_name == "file_tool":
            if hasattr(self.file_tool, method_name):
                method = getattr(self.file_tool, method_name)
                return method(**kwargs)
            raise ValueError(f"Method {method_name} not found on FileTool")
            
        elif tool_name == "python_calc":
            if hasattr(self.calc_tool, method_name):
                method = getattr(self.calc_tool, method_name)
                return method(**kwargs)
            raise ValueError(f"Method {method_name} not found on PythonCalculationTool")
            
        else:
            raise ValueError(f"Tool {tool_name} is not registered in ToolFabric")

# Global ToolFabric instance
tool_fabric = ToolFabric()
