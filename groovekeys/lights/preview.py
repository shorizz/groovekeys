"""A pretend keyboard light: remembers the level, touches no hardware.
For tests and for trying groovekeys on a laptop we can't control yet."""
from .base import Light


class PreviewLight(Light):
    name = "preview (no keyboard)"

    def __init__(self, levels=2):
        super().__init__()
        self.levels = levels
        self.level = 0
        self.history = []

    def get(self):
        return self.level

    def set(self, level):
        self.level = level
        self.history.append(level)
