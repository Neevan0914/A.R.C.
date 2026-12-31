"""The page in Settings with everything A.R.C. remembers."""

from __future__ import annotations

from datetime import datetime

from core.memories import Memory
from interface.list_page import ListPage, ListRow


class MemoryPage(ListPage):
    def __init__(self) -> None:
        super().__init__(
            "What A.R.C. remembers",
            "Only what you asked it to, newest first. It is kept in a plain file on this "
            "computer that anyone who uses it can open, so leave out important passwords.",
            "Nothing yet. Say or type “Arc, remember my bike is in the garage”.",
        )

    def set_memories(self, memories: list[Memory]) -> None:
        """Oldest first, as they are kept."""
        self.set_rows([
            ListRow(memory.id, memory.text, f"{saved:%b} {saved.day}, {saved.year}")
            for memory in reversed(memories)
            for saved in [datetime.fromtimestamp(memory.saved)]
        ])
