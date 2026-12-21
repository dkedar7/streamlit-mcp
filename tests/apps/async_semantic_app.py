"""An async semantic tool with no external dependencies."""
import asyncio

from streamlit_mcp import mcp_tool


@mcp_tool
async def compute_total(label: str):
    """Compute a result after yielding to the event loop."""
    await asyncio.sleep(0)
    if label == "fail":
        raise ValueError("cannot compute total")
    return {"label": label, "total": 42}
