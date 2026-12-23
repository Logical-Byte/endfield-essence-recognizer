"""发版脚本的单元测试。"""

from __future__ import annotations

import io
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).parent.parent.parent.parent.resolve()
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import scripts.release as release_module  # noqa: E402
from endfield_essence_recognizer.services.changelog_service import (  # noqa: E402
    parse_changelog,
)
from scripts.release import (  # noqa: E402
    ReleaseError,
    check_release,
    ensure_version_increases,
    execute_release,
    normalize_version,
    promote_unreleased,
    read_pyproject_version,
    update_pyproject_version,
    validate_release_changelog,
    validate_release_metadata,
)

_RELEASE_DATE = date(2026, 12, 23)

_PYPROJECT = """[project]
name = "demo"
version = "1.5.0"  # 当前版本

[tool.demo]
version = "9.9.9"
"""

_CHANGELOG = """# 更新日志

维护说明。

## 未发布

### 新增

- 新功能。

### 修复

- 修复问题。

## v1.5.0 - 2026-11-21

### 调整

- 旧调整。
"""

_RELEASED_CHANGELOG = """# 更新日志

维护说明。

## 未发布

## v1.6.0 - 2026-12-23

### 新增

- 新功能。

### 修复

- 修复问题。

## v1.5.0 - 2026-11-21

### 调整

- 旧调整。
"""


class TestVersions:
    """版本号格式与比较测试。"""

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("1.6.0", "1.6.0"),
            ("v1.6.0", "1.6.0"),
            (" V1.6.0 ", "1.6.0"),
        ],
    )
    def test_normalize_version(self, raw: str, expected: str) -> None:
        assert normalize_version(raw) == expected

    @pytest.mark.parametrize("raw", ["", "1.6", "1.6.0.1", "v1.6", "release-1.6.0"])
    def test_normalize_version_rejects_invalid_values(self, raw: str) -> None:
        with pytest.raises(ReleaseError, match="X.Y.Z"):
            normalize_version(raw)

    def test_ensure_version_increases(self) -> None:
        ensure_version_increases("1.6.0", "1.5.0")

        with pytest.raises(ReleaseError, match="必须大于"):
            ensure_version_increases("1.5.0", "1.5.0")
        with pytest.raises(ReleaseError, match="必须大于"):
            ensure_version_increases("1.4.9", "1.5.0")


class TestPyproject:
    """pyproject.toml 版本读写测试。"""

    def test_read_pyproject_version(self) -> None:
        assert read_pyproject_version(_PYPROJECT) == "1.5.0"

    def test_update_pyproject_version_only_changes_project_version(self) -> None:
        result = update_pyproject_version(_PYPROJECT, "1.6.0")

        assert read_pyproject_version(result) == "1.6.0"
        assert 'version = "9.9.9"' in result
        assert "# 当前版本" in result
        assert 'version = "1.6.0"  # 当前版本' in result

    def test_update_pyproject_version_preserves_crlf(self) -> None:
        result = update_pyproject_version(_PYPROJECT.replace("\n", "\r\n"), "1.6.0")

        assert 'version = "1.6.0"  # 当前版本\r\n' in result
        assert "\r\n" in result

    def test_update_pyproject_version_requires_project_section(self) -> None:
        with pytest.raises(ReleaseError, match="未找到"):
            update_pyproject_version('[tool.demo]\nname = "demo"\n', "1.6.0")


class TestChangelog:
    """CHANGELOG.md 版本整理与校验测试。"""

    def test_promote_unreleased(self) -> None:
        result = promote_unreleased(_CHANGELOG, "1.6.0", _RELEASE_DATE)

        assert result == _RELEASED_CHANGELOG

    def test_promote_unreleased_result_is_parseable(self) -> None:
        result = promote_unreleased(_CHANGELOG, "1.6.0", _RELEASE_DATE)
        entries = parse_changelog(result)

        assert [entry.version for entry in entries] == ["1.6.0", "1.5.0"]
        assert entries[0].date == "2026-12-23"
        assert entries[0].sections[0].items == ["新功能。"]
        assert entries[1].version == "1.5.0"

    def test_promote_unreleased_preserves_crlf(self) -> None:
        result = promote_unreleased(
            _CHANGELOG.replace("\n", "\r\n"),
            "1.6.0",
            _RELEASE_DATE,
        )

        assert result == _RELEASED_CHANGELOG.replace("\n", "\r\n")

    def test_promote_unreleased_rejects_missing_unreleased(self) -> None:
        markdown = _CHANGELOG.replace("## 未发布", "## 已发布")

        with pytest.raises(ReleaseError, match="缺少"):
            promote_unreleased(markdown, "1.6.0", _RELEASE_DATE)

    def test_promote_unreleased_rejects_empty_section(self) -> None:
        markdown = "# 更新日志\n\n## 未发布\n\n## v1.5.0 - 2026-11-21\n"

        with pytest.raises(ReleaseError, match="没有可发布"):
            promote_unreleased(markdown, "1.6.0", _RELEASE_DATE)

    def test_promote_unreleased_requires_category(self) -> None:
        markdown = "# 更新日志\n\n## 未发布\n\n- 未分类条目\n"

        with pytest.raises(ReleaseError, match="没有可发布"):
            promote_unreleased(markdown, "1.6.0", _RELEASE_DATE)

    def test_promote_unreleased_rejects_existing_version(self) -> None:
        with pytest.raises(ReleaseError, match="已存在"):
            promote_unreleased(_CHANGELOG, "1.5.0", _RELEASE_DATE)

    def test_promote_unreleased_requires_unreleased_first(self) -> None:
        markdown = _CHANGELOG.replace(
            "## 未发布",
            "## 说明\n\n## 未发布",
        )

        with pytest.raises(ReleaseError, match="第一个二级标题"):
            promote_unreleased(markdown, "1.6.0", _RELEASE_DATE)

    def test_validate_release_changelog(self) -> None:
        validate_release_changelog(_RELEASED_CHANGELOG, "1.6.0")

    def test_validate_release_changelog_requires_version_section(self) -> None:
        with pytest.raises(ReleaseError, match="缺少"):
            validate_release_changelog(_CHANGELOG, "1.6.0")

    def test_validate_release_changelog_requires_date_format(self) -> None:
        markdown = _RELEASED_CHANGELOG.replace(
            "## v1.6.0 - 2026-12-23",
            "## v1.6.0",
        )

        with pytest.raises(ReleaseError, match="标题格式"):
            validate_release_changelog(markdown, "1.6.0")

    def test_validate_release_changelog_requires_entries(self) -> None:
        markdown = """# 更新日志

## v1.6.0 - 2026-12-23

### 新增

## v1.5.0 - 2026-11-21

### 调整

- 旧调整。
"""

        with pytest.raises(ReleaseError, match="没有条目"):
            validate_release_changelog(markdown, "1.6.0")

    def test_validate_release_metadata(self) -> None:
        updated_pyproject = update_pyproject_version(_PYPROJECT, "1.6.0")
        validate_release_metadata(updated_pyproject, _RELEASED_CHANGELOG, "1.6.0")

        with pytest.raises(ReleaseError, match="不一致"):
            validate_release_metadata(
                updated_pyproject,
                _RELEASED_CHANGELOG,
                "1.7.0",
            )


def _git(repo: Path, *args: str) -> str:
    """在临时仓库中执行 git 并返回标准输出。"""
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout.strip()


@pytest.fixture()
def release_repo(tmp_path: Path) -> tuple[Path, Path]:
    """创建带本地 bare remote 的临时 git 仓库。"""
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", str(remote))

    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "dev")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "config", "core.autocrlf", "false")

    (repo / "pyproject.toml").write_text(_PYPROJECT, encoding="utf-8")
    (repo / "CHANGELOG.md").write_text(_CHANGELOG, encoding="utf-8")
    (repo / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")
    _git(repo, "remote", "add", "origin", str(remote))
    _git(repo, "push", "-u", "origin", "dev")

    return repo, remote


def _noop_uv_sync(_root: Path) -> None:
    """测试中跳过真实的 uv sync。"""


def _fake_uv_sync(root: Path) -> None:
    """模拟 uv sync 更新 uv.lock。"""
    (root / "uv.lock").write_text("version = 1\n# synced\n", encoding="utf-8")


def _write_release_metadata(root: Path) -> None:
    """写入一组版本号与 CHANGELOG 匹配的发版元数据。"""
    (root / "pyproject.toml").write_text(
        update_pyproject_version(_PYPROJECT, "1.6.0"), encoding="utf-8"
    )
    (root / "CHANGELOG.md").write_text(_RELEASED_CHANGELOG, encoding="utf-8")


def _add_remote(repo: Path, name: str) -> Path:
    """为临时仓库增加一个同时包含初始 dev 的本地 bare remote。"""
    remote = repo.parent / f"{name}.git"
    _git(repo.parent, "init", "--bare", str(remote))
    _git(repo, "remote", "add", name, str(remote))
    _git(repo, "push", "-u", name, "dev")
    return remote


def test_check_release_accepts_matching_metadata(tmp_path: Path) -> None:
    _write_release_metadata(tmp_path)

    check_release("v1.6.0", tmp_path)


def test_check_release_rejects_version_mismatch(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(_PYPROJECT, encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text(_RELEASED_CHANGELOG, encoding="utf-8")

    with pytest.raises(ReleaseError, match="不一致"):
        check_release("v1.6.0", tmp_path)


def test_main_check_rejects_dry_run_combination() -> None:
    assert release_module.main(["--check", "1.6.0", "--dry-run"]) == 1


def test_main_check_runs_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(release_module, "check_release", calls.append)

    assert release_module.main(["--check", "v1.6.0"]) == 0
    assert calls == ["v1.6.0"]


def test_main_passes_remote_and_dry_run_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str | None, bool]] = []

    def fake_execute(
        version: str,
        *,
        remote: str | None = None,
        dry_run: bool = False,
    ) -> None:
        calls.append((version, remote, dry_run))

    monkeypatch.setattr(release_module, "execute_release", fake_execute)

    assert release_module.main(["1.6.0", "--remote", "upstream", "--dry-run"]) == 0
    assert calls == [("1.6.0", "upstream", True)]


def test_execute_release_commits_tags_and_pushes(
    release_repo: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, remote = release_repo
    original_run_git = release_module._run_git
    git_commands: list[list[str]] = []

    def record_git(
        root: Path,
        args: list[str],
        *,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        git_commands.append(list(args))
        return original_run_git(root, args, check=check)

    monkeypatch.setattr(release_module, "_run_git", record_git)
    monkeypatch.setattr(release_module, "_run_uv_sync", _fake_uv_sync)

    execute_release("1.6.0", repo, remote="origin", today=_RELEASE_DATE)

    pyproject_text = (repo / "pyproject.toml").read_text(encoding="utf-8")
    assert read_pyproject_version(pyproject_text) == "1.6.0"
    assert (repo / "CHANGELOG.md").read_text(encoding="utf-8") == (_RELEASED_CHANGELOG)
    assert _git(repo, "log", "-1", "--format=%s") == "chore: release 1.6.0"
    assert _git(repo, "status", "--porcelain") == ""
    assert _git(repo, "rev-parse", "HEAD") == _git(
        remote, "rev-parse", "refs/heads/dev"
    )
    assert _git(remote, "tag", "--list", "v1.6.0") == "v1.6.0"

    changed_files = set(
        _git(
            repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"
        ).splitlines()
    )
    assert {"pyproject.toml", "uv.lock", "CHANGELOG.md"} <= changed_files

    push_commands = [command for command in git_commands if command[0] == "push"]
    assert len(push_commands) == 1
    assert "--atomic" in push_commands[0]
    assert "HEAD:refs/heads/dev" in push_commands[0]
    assert "refs/tags/v1.6.0" in push_commands[0]


def test_execute_release_dry_run_does_not_modify_repository(
    release_repo: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, remote = release_repo
    original_head = _git(repo, "rev-parse", "HEAD")
    original_run_git = release_module._run_git
    git_commands: list[list[str]] = []

    def record_git(
        root: Path,
        args: list[str],
        *,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        git_commands.append(list(args))
        return original_run_git(root, args, check=check)

    monkeypatch.setattr(release_module, "_run_git", record_git)

    execute_release("1.6.0", repo, remote="origin", dry_run=True, today=_RELEASE_DATE)

    assert (
        read_pyproject_version((repo / "pyproject.toml").read_text(encoding="utf-8"))
        == "1.5.0"
    )
    assert (repo / "CHANGELOG.md").read_text(encoding="utf-8") == _CHANGELOG
    assert _git(repo, "rev-parse", "HEAD") == original_head
    assert _git(repo, "status", "--porcelain") == ""
    assert _git(repo, "tag", "--list", "v1.6.0") == ""
    assert _git(remote, "rev-parse", "refs/heads/dev") == original_head
    assert all(
        command[0] not in {"fetch", "ls-remote", "push"} for command in git_commands
    )


def test_execute_release_rejects_dirty_worktree(
    release_repo: tuple[Path, Path],
) -> None:
    repo, _remote = release_repo
    (repo / "uv.lock").write_text("dirty\n", encoding="utf-8")

    with pytest.raises(ReleaseError, match="工作区"):
        execute_release("1.6.0", repo, remote="origin", today=_RELEASE_DATE)

    assert (
        read_pyproject_version((repo / "pyproject.toml").read_text(encoding="utf-8"))
        == "1.5.0"
    )


def test_execute_release_rejects_existing_tag(
    release_repo: tuple[Path, Path],
) -> None:
    repo, _remote = release_repo
    _git(repo, "tag", "v1.6.0")

    with pytest.raises(ReleaseError, match="本地已存在 tag"):
        execute_release("1.6.0", repo, remote="origin", today=_RELEASE_DATE)


def test_execute_release_rejects_remote_ahead(
    release_repo: tuple[Path, Path],
) -> None:
    repo, remote = release_repo
    other_clone = repo.parent / "other-clone"
    _git(repo.parent, "clone", "-b", "dev", str(remote), str(other_clone))
    _git(other_clone, "config", "user.name", "Test")
    _git(other_clone, "config", "user.email", "test@example.com")
    _git(other_clone, "config", "commit.gpgsign", "false")
    (other_clone / "uv.lock").write_text("remote ahead\n", encoding="utf-8")
    _git(other_clone, "add", "uv.lock")
    _git(other_clone, "commit", "-m", "remote ahead")
    _git(other_clone, "push", "origin", "dev")

    original_head = _git(repo, "rev-parse", "HEAD")
    assert _git(remote, "rev-parse", "refs/heads/dev") != original_head

    with pytest.raises(ReleaseError, match="不一致"):
        execute_release("1.6.0", repo, remote="origin", today=_RELEASE_DATE)

    assert (
        read_pyproject_version((repo / "pyproject.toml").read_text(encoding="utf-8"))
        == "1.5.0"
    )
    assert _git(repo, "rev-parse", "HEAD") == original_head
    assert _git(repo, "tag", "--list", "v1.6.0") == ""


def test_execute_release_rejects_remote_existing_tag(
    release_repo: tuple[Path, Path],
) -> None:
    repo, _remote = release_repo
    _git(repo, "tag", "v1.6.0")
    _git(repo, "push", "origin", "v1.6.0")
    _git(repo, "tag", "-d", "v1.6.0")

    with pytest.raises(ReleaseError, match="已存在 tag"):
        execute_release("1.6.0", repo, remote="origin", today=_RELEASE_DATE)

    assert (
        read_pyproject_version((repo / "pyproject.toml").read_text(encoding="utf-8"))
        == "1.5.0"
    )
    assert _git(repo, "tag", "--list", "v1.6.0") == ""


def test_execute_release_rejects_remote_with_different_push_url(
    release_repo: tuple[Path, Path],
) -> None:
    """预检与推送必须指向同一个仓库，地址不一致时直接拒绝。"""
    repo, _remote = release_repo
    push_target = repo.parent / "push-target.git"
    _git(repo.parent, "init", "--bare", str(push_target))
    _git(repo, "remote", "set-url", "--push", "origin", str(push_target))
    original_head = _git(repo, "rev-parse", "HEAD")

    with pytest.raises(ReleaseError, match="fetch 地址与 push 地址不一致"):
        execute_release("1.6.0", repo, remote="origin", today=_RELEASE_DATE)

    assert (
        read_pyproject_version((repo / "pyproject.toml").read_text(encoding="utf-8"))
        == "1.5.0"
    )
    assert _git(repo, "rev-parse", "HEAD") == original_head
    assert _git(repo, "tag", "--list", "v1.6.0") == ""
    assert _git(repo, "status", "--porcelain") == ""


def test_execute_release_checks_uv_before_writing(
    release_repo: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, _remote = release_repo
    original_head = _git(repo, "rev-parse", "HEAD")
    monkeypatch.setattr(release_module, "_find_uv_path", lambda: None)

    with pytest.raises(ReleaseError, match="uv"):
        execute_release("1.6.0", repo, remote="origin", today=_RELEASE_DATE)

    assert (
        read_pyproject_version((repo / "pyproject.toml").read_text(encoding="utf-8"))
        == "1.5.0"
    )
    assert (repo / "CHANGELOG.md").read_text(encoding="utf-8") == _CHANGELOG
    assert _git(repo, "rev-parse", "HEAD") == original_head
    assert _git(repo, "status", "--porcelain") == ""
    assert _git(repo, "tag", "--list", "v1.6.0") == ""


def test_execute_release_rolls_back_when_uv_sync_fails(
    release_repo: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, remote = release_repo
    original_head = _git(repo, "rev-parse", "HEAD")
    original_uv_lock = (repo / "uv.lock").read_text(encoding="utf-8")

    def fail_uv_sync(root: Path) -> None:
        (root / "uv.lock").write_text("partial update\n", encoding="utf-8")
        raise ReleaseError("uv sync 模拟失败")

    monkeypatch.setattr(release_module, "_run_uv_sync", fail_uv_sync)

    with pytest.raises(ReleaseError, match="uv sync 模拟失败"):
        execute_release("1.6.0", repo, remote="origin", today=_RELEASE_DATE)

    assert (
        read_pyproject_version((repo / "pyproject.toml").read_text(encoding="utf-8"))
        == "1.5.0"
    )
    assert (repo / "CHANGELOG.md").read_text(encoding="utf-8") == _CHANGELOG
    assert (repo / "uv.lock").read_text(encoding="utf-8") == original_uv_lock
    assert _git(repo, "rev-parse", "HEAD") == original_head
    assert _git(repo, "status", "--porcelain") == ""
    assert _git(repo, "tag", "--list", "v1.6.0") == ""
    assert _git(repo, "rev-parse", "HEAD") == _git(
        remote, "rev-parse", "refs/heads/dev"
    )


def test_execute_release_rolls_back_when_push_fails(
    release_repo: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, remote = release_repo
    original_head = _git(repo, "rev-parse", "HEAD")
    original_run_git = release_module._run_git

    def fail_push(
        root: Path,
        args: list[str],
        *,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        if args and args[0] == "push":
            raise ReleaseError("push 模拟失败")
        return original_run_git(root, args, check=check)

    monkeypatch.setattr(release_module, "_run_uv_sync", _noop_uv_sync)
    monkeypatch.setattr(release_module, "_run_git", fail_push)

    with pytest.raises(ReleaseError, match="push 模拟失败"):
        execute_release("1.6.0", repo, remote="origin", today=_RELEASE_DATE)

    assert (
        read_pyproject_version((repo / "pyproject.toml").read_text(encoding="utf-8"))
        == "1.5.0"
    )
    assert (repo / "CHANGELOG.md").read_text(encoding="utf-8") == _CHANGELOG
    assert _git(repo, "rev-parse", "HEAD") == original_head
    assert _git(repo, "status", "--porcelain") == ""
    assert _git(repo, "tag", "--list", "v1.6.0") == ""
    assert _git(repo, "rev-parse", "HEAD") == _git(
        remote, "rev-parse", "refs/heads/dev"
    )


def test_execute_release_keeps_local_state_when_push_result_uncertain(
    release_repo: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """推送已在远端生效但报告失败时，不能删掉本地提交与 tag。"""
    repo, remote = release_repo
    original_run_git = release_module._run_git

    def push_then_fail(
        root: Path,
        args: list[str],
        *,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        result = original_run_git(root, args, check=check)
        if args and args[0] == "push":
            raise ReleaseError("推送响应连接被重置")
        return result

    monkeypatch.setattr(release_module, "_run_uv_sync", _noop_uv_sync)
    monkeypatch.setattr(release_module, "_run_git", push_then_fail)

    with pytest.raises(ReleaseError, match="无法确认推送"):
        execute_release("1.6.0", repo, remote="origin", today=_RELEASE_DATE)

    assert _git(repo, "log", "-1", "--format=%s") == "chore: release 1.6.0"
    assert _git(repo, "tag", "--list", "v1.6.0") == "v1.6.0"
    assert _git(repo, "rev-parse", "HEAD") == _git(
        remote, "rev-parse", "refs/heads/dev"
    )
    assert _git(remote, "tag", "--list", "v1.6.0") == "v1.6.0"


def test_execute_release_rolls_back_on_keyboard_interrupt(
    release_repo: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ctrl-C 中断时要先回滚已改的文件，再继续抛出中断。"""
    repo, _remote = release_repo
    original_head = _git(repo, "rev-parse", "HEAD")
    original_lock = (repo / "uv.lock").read_text(encoding="utf-8")

    def interrupt_uv_sync(root: Path) -> None:
        (root / "uv.lock").write_text("partial update\n", encoding="utf-8")
        raise KeyboardInterrupt

    monkeypatch.setattr(release_module, "_run_uv_sync", interrupt_uv_sync)

    with pytest.raises(KeyboardInterrupt):
        execute_release("1.6.0", repo, remote="origin", today=_RELEASE_DATE)

    assert (
        read_pyproject_version((repo / "pyproject.toml").read_text(encoding="utf-8"))
        == "1.5.0"
    )
    assert (repo / "CHANGELOG.md").read_text(encoding="utf-8") == _CHANGELOG
    assert (repo / "uv.lock").read_text(encoding="utf-8") == original_lock
    assert _git(repo, "rev-parse", "HEAD") == original_head
    assert _git(repo, "status", "--porcelain") == ""
    assert _git(repo, "tag", "--list", "v1.6.0") == ""


def test_execute_release_rejects_non_dev_branch(
    release_repo: tuple[Path, Path],
) -> None:
    repo, _remote = release_repo
    original_head = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-b", "feature/release-test")

    with pytest.raises(ReleaseError, match="请在 dev 分支"):
        execute_release("1.6.0", repo, remote="origin", today=_RELEASE_DATE)

    assert (
        read_pyproject_version((repo / "pyproject.toml").read_text(encoding="utf-8"))
        == "1.5.0"
    )
    assert _git(repo, "rev-parse", "HEAD") == original_head


def test_execute_release_rejects_unknown_remote(
    release_repo: tuple[Path, Path],
) -> None:
    repo, _remote = release_repo
    original_head = _git(repo, "rev-parse", "HEAD")

    with pytest.raises(ReleaseError, match="未找到 remote"):
        execute_release("1.6.0", repo, remote="upstream", today=_RELEASE_DATE)

    assert (
        read_pyproject_version((repo / "pyproject.toml").read_text(encoding="utf-8"))
        == "1.5.0"
    )
    assert _git(repo, "rev-parse", "HEAD") == original_head


def test_execute_release_confirms_remote_when_omitted(
    release_repo: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, remote = release_repo
    prompts: list[str] = []

    def fake_prompt(prompt: str) -> str:
        prompts.append(prompt)
        return "y"

    monkeypatch.setattr(release_module, "_prompt_user", fake_prompt)
    monkeypatch.setattr(release_module, "_run_uv_sync", _fake_uv_sync)

    execute_release("1.6.0", repo, today=_RELEASE_DATE)

    assert len(prompts) == 1
    assert "确认继续" in prompts[0]
    output = capsys.readouterr().out
    assert "目标 remote：origin" in output
    assert "目标分支：dev；tag：v1.6.0" in output
    assert _git(remote, "tag", "--list", "v1.6.0") == "v1.6.0"


def test_execute_release_cancels_when_confirmation_rejected(
    release_repo: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, _remote = release_repo
    original_head = _git(repo, "rev-parse", "HEAD")
    monkeypatch.setattr(release_module, "_prompt_user", lambda _prompt: "n")

    with pytest.raises(ReleaseError, match="取消"):
        execute_release("1.6.0", repo, today=_RELEASE_DATE)

    assert (
        read_pyproject_version((repo / "pyproject.toml").read_text(encoding="utf-8"))
        == "1.5.0"
    )
    assert (repo / "CHANGELOG.md").read_text(encoding="utf-8") == _CHANGELOG
    assert _git(repo, "rev-parse", "HEAD") == original_head
    assert _git(repo, "tag", "--list", "v1.6.0") == ""


def test_execute_release_selects_remote_interactively(
    release_repo: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, origin_remote = release_repo
    upstream_remote = _add_remote(repo, "upstream")
    original_head = _git(repo, "rev-parse", "HEAD")
    answers = iter(["upstream", "y"])

    monkeypatch.setattr(release_module, "_prompt_user", lambda _prompt: next(answers))
    monkeypatch.setattr(release_module, "_run_uv_sync", _fake_uv_sync)

    execute_release("1.6.0", repo, today=_RELEASE_DATE)

    assert _git(upstream_remote, "rev-parse", "refs/heads/dev") == _git(
        repo, "rev-parse", "HEAD"
    )
    assert _git(upstream_remote, "tag", "--list", "v1.6.0") == "v1.6.0"
    assert _git(origin_remote, "rev-parse", "refs/heads/dev") == original_head
    assert _git(origin_remote, "tag", "--list", "v1.6.0") == ""


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://user:secret@example.com/repo.git",
            "https://***@example.com/repo.git",
        ),
        ("https://token@example.com/repo.git", "https://***@example.com/repo.git"),
        ("https://example.com/repo.git", "https://example.com/repo.git"),
        ("git@github.com:org/repo.git", "git@github.com:org/repo.git"),
        (
            "https://example.com/repo.git?access_token=token-secret",
            "https://example.com/repo.git?access_token=***",
        ),
        (
            "https://user:secret@example.com/repo.git?token=token-secret&ref=main",
            "https://***@example.com/repo.git?token=***&ref=main",
        ),
        (
            "https://example.com/repo.git?ref=main",
            "https://example.com/repo.git?ref=main",
        ),
    ],
)
def test_redact_remote_url_hides_credentials(url: str, expected: str) -> None:
    assert release_module._redact_remote_url(url) == expected


def test_run_git_redacts_credentials_in_failure_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """git 失败时，命令与 stderr 中的 URL 凭据都要先脱敏。"""

    def fake_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["git"],
            returncode=1,
            stdout="",
            stderr=(
                "fatal: unable to access "
                "'https://user:stderr-secret@example.com/repo.git"
                "?access_token=stderr-token': Could not resolve host"
            ),
        )

    monkeypatch.setattr(release_module.subprocess, "run", fake_run)

    with pytest.raises(ReleaseError) as exc_info:
        release_module._run_git(
            tmp_path,
            [
                "ls-remote",
                "https://user:command-secret@example.com/repo.git?token=command-token",
            ],
        )

    message = str(exc_info.value)
    assert "command-secret" not in message
    assert "command-token" not in message
    assert "stderr-secret" not in message
    assert "stderr-token" not in message
    assert "https://***@example.com/repo.git" in message
    assert "token=***" in message


def test_rollback_redacts_credentials_in_git_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """回滚步骤记录 git stderr 时也要脱敏。"""

    def fake_run_git(
        _root: Path,
        args: list[str],
        *,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        assert check is False
        return subprocess.CompletedProcess(
            args=["git", *args],
            returncode=1,
            stdout="",
            stderr=(
                "fatal: unable to access "
                "'https://user:rollback-secret@example.com/repo.git"
                "?token=rollback-token'"
            ),
        )

    monkeypatch.setattr(release_module, "_run_git", fake_run_git)

    problems = release_module._rollback_release(
        tmp_path,
        original_head="original-head",
        release_commit=None,
        tag="v1.6.0",
        tagged=True,
        git_touched=False,
        snapshots=[],
    )

    assert len(problems) == 1
    assert "rollback-secret" not in problems[0]
    assert "rollback-token" not in problems[0]
    assert "https://***@example.com/repo.git" in problems[0]
    assert "token=***" in problems[0]


def test_execute_release_does_not_print_remote_credentials(
    release_repo: tuple[Path, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, _remote = release_repo
    _git(
        repo,
        "remote",
        "set-url",
        "--push",
        "origin",
        "https://user:secret@example.com/repo.git",
    )

    execute_release("1.6.0", repo, remote="origin", dry_run=True, today=_RELEASE_DATE)

    output = capsys.readouterr().out
    assert "user:secret" not in output
    assert "https://***@example.com/repo.git" in output


def test_execute_release_requires_remote_without_tty(
    release_repo: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, _remote = release_repo
    monkeypatch.setattr(release_module.sys, "stdin", io.StringIO(""))

    with pytest.raises(ReleaseError, match="--remote"):
        execute_release("1.6.0", repo, today=_RELEASE_DATE)

    assert (
        read_pyproject_version((repo / "pyproject.toml").read_text(encoding="utf-8"))
        == "1.5.0"
    )
