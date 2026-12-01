"""
Message abstraction.

Represents a single conversation message.
"""

from dataclasses import dataclass


@dataclass
class Message:

    role: str
    content: str


class StructuredChatPrompt(str):
    """Rendered prompt with separately allocated model roles."""

    def __new__(cls, text: str, system_instruction: str, messages: list[Message]):
        prompt = super().__new__(cls, text)
        prompt._system_instruction = system_instruction
        prompt._model_messages = tuple((msg.role, msg.content) for msg in messages)
        return prompt

    def model_input(self) -> tuple[str, list[Message]]:
        return self._system_instruction, [Message(role, content) for role, content in self._model_messages]

    def __getnewargs__(self):
        return (str(self), *self.model_input())
