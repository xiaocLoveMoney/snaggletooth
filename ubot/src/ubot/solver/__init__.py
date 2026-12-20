"""求解器子包。"""

from ubot.solver.llm import LlmError, OpenAiCompatibleClient, extract_json
from ubot.solver.text_solver import solve_text_questions

__all__ = ["LlmError", "OpenAiCompatibleClient", "extract_json", "solve_text_questions"]
