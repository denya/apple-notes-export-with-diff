"""Version handling for Apple NoteStore databases."""

from __future__ import annotations

from dataclasses import dataclass
from functools import total_ordering


@total_ordering
@dataclass
class AppleNoteStoreVersion:
    version_number: int = -1
    platform: int = 1

    VERSION_PLATFORM_IOS = 1
    VERSION_PLATFORM_MAC = 2

    IOS_VERSION_26 = 26
    IOS_VERSION_18 = 18
    IOS_VERSION_17 = 17
    IOS_VERSION_16 = 16
    IOS_VERSION_15 = 15
    IOS_VERSION_14 = 14
    IOS_VERSION_13 = 13
    IOS_VERSION_12 = 12
    IOS_VERSION_11 = 11
    IOS_VERSION_10 = 10
    IOS_VERSION_9 = 9
    IOS_LEGACY_VERSION = 8
    IOS_VERSION_UNKNOWN = -1

    def _coerce(self, other: object) -> int | None:
        if isinstance(other, AppleNoteStoreVersion):
            return other.version_number
        if isinstance(other, int):
            return other
        return None

    def __eq__(self, other: object) -> bool:
        other_value = self._coerce(other)
        if other_value is None:
            return False
        return self.version_number == other_value

    def __lt__(self, other: object) -> bool:
        other_value = self._coerce(other)
        if other_value is None:
            return NotImplemented
        return self.version_number < other_value

    def legacy(self) -> bool:
        return self.version_number == self.IOS_LEGACY_VERSION

    def modern(self) -> bool:
        return self.version_number > self.IOS_LEGACY_VERSION

    def unknown(self) -> bool:
        return self.version_number < 0

    def same_platform(self, other: AppleNoteStoreVersion) -> bool:
        return self.platform == other.platform

    def __str__(self) -> str:
        suffix = " on Mac" if self.platform == self.VERSION_PLATFORM_MAC else ""
        return f"{self.version_number}{suffix}"
