"""应用内更新日志的数据结构。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class ChangelogSection(BaseModel):
    """更新日志中的一个分类段落，例如「新增」「修复」。"""

    title: str
    items: list[str]


class ChangelogEntry(BaseModel):
    """一个版本的更新日志；未发布内容没有版本号与日期。"""

    version: str | None = None
    date: str | None = None
    unreleased: bool = False
    sections: list[ChangelogSection] = Field(default_factory=list)


class ChangelogResponse(BaseModel):
    """更新日志接口响应，条目保持最新版本在前。"""

    entries: list[ChangelogEntry]
