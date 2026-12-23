"""读取并解析随应用分发的 CHANGELOG.md。"""

from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING

from endfield_essence_recognizer.core.path import get_root_dir
from endfield_essence_recognizer.schemas.changelog import (
    ChangelogEntry,
    ChangelogSection,
)
from endfield_essence_recognizer.utils.log import logger

if TYPE_CHECKING:
    from pathlib import Path

_ENTRY_RE = re.compile(r"^##\s+(.+?)\s*$")
_SECTION_RE = re.compile(r"^###\s+(.+?)\s*$")
_ITEM_RE = re.compile(r"^-\s+(.+?)\s*$")
_VERSION_ENTRY_RE = re.compile(
    r"^[vV]?(?P<version>\d+\.\d+\.\d+)"
    r"(?:\s+-\s+(?P<date>\d{4}-\d{2}-\d{2}))?$"
)
_UNRELEASED_TITLES = {"未发布", "Unreleased", "unreleased"}


def parse_changelog(markdown: str) -> list[ChangelogEntry]:
    """把受控格式的 Markdown 更新日志解析为结构化条目。

    仅识别 ``## 版本 - 日期`` / ``## 未发布``、``### 分类`` 与 ``- 条目``
    三级结构；其他说明文字与非版本标题会被忽略，便于在文件开头写维护说明。
    日期可省略，存在时必须是合法的 ``YYYY-MM-DD``。

    Args:
        markdown: 更新日志 Markdown 原文。

    Returns:
        按文件顺序排列的更新日志条目。
    """
    entries: list[ChangelogEntry] = []
    current_entry: ChangelogEntry | None = None
    current_section: ChangelogSection | None = None

    def close_section() -> None:
        """把当前分类写入所属条目，空分类直接丢弃。"""
        nonlocal current_section
        if (
            current_entry is not None
            and current_section is not None
            and current_section.items
        ):
            current_entry.sections.append(current_section)
        current_section = None

    def close_entry() -> None:
        """结束当前条目；没有任何分类内容的条目会被丢弃。"""
        nonlocal current_entry
        close_section()
        if current_entry is not None and current_entry.sections:
            entries.append(current_entry)
        current_entry = None

    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        entry_match = _ENTRY_RE.match(line)
        if entry_match:
            close_entry()
            heading = entry_match.group(1)
            if heading in _UNRELEASED_TITLES:
                current_entry = ChangelogEntry(unreleased=True)
                continue
            entry_heading = _VERSION_ENTRY_RE.match(heading)
            if entry_heading is None:
                continue
            date_part = entry_heading.group("date")
            if date_part is not None:
                try:
                    date.fromisoformat(date_part)
                except ValueError:
                    continue
            current_entry = ChangelogEntry(
                version=entry_heading.group("version"),
                date=date_part,
            )
            continue

        section_match = _SECTION_RE.match(line)
        if section_match:
            close_section()
            if current_entry is not None:
                current_section = ChangelogSection(
                    title=section_match.group(1), items=[]
                )
            continue

        item_match = _ITEM_RE.match(line)
        if item_match and current_section is not None:
            current_section.items.append(item_match.group(1))

    close_entry()
    return entries


def get_changelog_path() -> Path:
    """返回更新日志文件路径：开发时为仓库根目录，打包后为安装目录。"""
    return get_root_dir() / "CHANGELOG.md"


def load_changelog(path: Path | None = None) -> list[ChangelogEntry]:
    """读取并解析本地更新日志。

    文件缺失、无法读取或编码无效时记录日志并抛出异常，由接口层返回错误，
    避免前端把读取失败误判为日志为空。

    Args:
        path: 可选的更新日志路径；不传时使用随安装目录分发的 CHANGELOG.md。

    Returns:
        按文件顺序排列的更新日志条目。

    Raises:
        OSError: 文件缺失或无法读取。
        UnicodeError: 文件不是有效的 UTF-8。
    """
    changelog_path = path or get_changelog_path()
    try:
        markdown = changelog_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        logger.warning("读取更新日志失败: {}", exc)
        raise
    return parse_changelog(markdown)
