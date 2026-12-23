"""更新日志解析与读取的单元测试。"""

from pathlib import Path

import pytest

from endfield_essence_recognizer.services.changelog_service import (
    get_changelog_path,
    load_changelog,
    parse_changelog,
)

_SAMPLE = """# 更新日志

这段说明文字不应被解析。

## 未发布

### 新增

- 第一条新功能
- 第二条新功能

## v1.2.3 - 2026-01-02

### 修复

- 修掉一个问题

### 空分类

## v1.0.0 - 2025-01-01

### 调整

- 调整默认值
"""


def test_parse_changelog_reads_entries_and_sections() -> None:
    entries = parse_changelog(_SAMPLE)

    assert [entry.version for entry in entries] == [None, "1.2.3", "1.0.0"]
    assert entries[0].unreleased is True
    assert entries[0].sections[0].title == "新增"
    assert entries[0].sections[0].items == ["第一条新功能", "第二条新功能"]
    assert entries[1].date == "2026-01-02"
    assert len(entries[1].sections) == 1
    assert entries[1].sections[0].items == ["修掉一个问题"]
    assert all(section.items for entry in entries for section in entry.sections)


def test_parse_changelog_ignores_unknown_lines() -> None:
    entries = parse_changelog(
        """
## v1.0.0 - 2025-01-01

### 新增

普通段落不是列表条目
- 有效条目
"""
    )

    assert entries[0].sections[0].items == ["有效条目"]


def test_parse_changelog_ignores_non_version_headings() -> None:
    entries = parse_changelog("## 说明\n\n### 分类\n\n- 说明条目\n")

    assert entries == []


def test_parse_changelog_ignores_malformed_version_headings() -> None:
    entries = parse_changelog(
        """
## v1.6 - 2026-01-01

### 新增

- 缺少修订号

## v1.6.0 - 2026-13-99

### 新增

- 非法日期
"""
    )

    assert entries == []


def test_parse_changelog_ignores_explanatory_h2_between_entries() -> None:
    entries = parse_changelog(
        """
## v1.5.0 - 2025-01-01

### 修复

- 旧修复

## 说明

### 分类

- 不应挂到上一个版本

## v1.4.0 - 2025-01-01

### 修复

- 更早的修复
"""
    )

    assert [entry.version for entry in entries] == ["1.5.0", "1.4.0"]
    assert entries[0].sections[0].items == ["旧修复"]
    assert entries[1].sections[0].items == ["更早的修复"]


def test_load_changelog_raises_when_file_missing(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        load_changelog(tmp_path / "missing.md")


def test_load_changelog_raises_on_invalid_utf8(tmp_path: Path) -> None:
    changelog_path = tmp_path / "CHANGELOG.md"
    changelog_path.write_bytes(b"\xff\xfe\xfd")

    with pytest.raises(UnicodeError):
        load_changelog(changelog_path)


def test_load_changelog_reads_utf8(tmp_path: Path) -> None:
    changelog_path = tmp_path / "CHANGELOG.md"
    changelog_path.write_text(_SAMPLE, encoding="utf-8")

    entries = load_changelog(changelog_path)

    assert entries[1].version == "1.2.3"


def test_repository_changelog_is_parseable() -> None:
    entries = load_changelog(get_changelog_path())

    assert entries, "仓库根目录的 CHANGELOG.md 应至少包含一个带内容的版本条目"
    assert all(entry.sections for entry in entries)
