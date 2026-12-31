"""Tools that agents can use. Every function marked @tool in this folder is one."""
from typing import Annotated

from agentflow import tool


@tool(label="Count words")
def count_words(text: Annotated[str, "The text to measure"]) -> int:
    """Count the words in some text."""
    return len(text.split())
