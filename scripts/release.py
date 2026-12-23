"""一条命令完成发版：更新版本号、整理更新日志、提交、打标签并推送。

用法：
    uv run python scripts/release.py X.Y.Z --remote upstream
    uv run python scripts/release.py X.Y.Z --remote upstream --dry-run
    uv run python scripts/release.py X.Y.Z  # 交互选择并确认目标 remote
    uv run python scripts/release.py --check vX.Y.Z

发版流程：
1. 检查当前分支为 dev 且工作区干净；
2. 选择目标 remote；未传 --remote 时要求在终端中确认；
3. 校验本地 dev 与目标 remote 的 dev 一致，并确认本地与远端不存在目标 tag；
4. 将 pyproject.toml 的 [project].version 更新为 X.Y.Z，并执行 uv sync；
5. 把 CHANGELOG.md 的「未发布」小节改为「vX.Y.Z - 当天日期」，再在顶部插入空「未发布」；
6. 提交上述文件，创建并推送 tag vX.Y.Z。

提交与 tag 通过一次原子 push 推送到目标 remote，避免只推了一半。
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tomllib
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import unquote_plus, urlsplit, urlunsplit

if TYPE_CHECKING:
    from collections.abc import Sequence

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RELEASE_BRANCH = "dev"

_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
_PYPROJECT_VERSION_LINE_RE = re.compile(
    r"^(?P<prefix>\s*version\s*=\s*)(?P<quote>['\"])"
    r"(?P<value>[^'\"]*)(?P=quote)(?P<suffix>.*)$"
)
_H2_HEADING_RE = re.compile(r"^##\s+(?P<title>.+?)\s*$")
_H3_HEADING_RE = re.compile(r"^###\s+(?P<title>.+?)\s*$")
_VERSION_HEADING_PREFIX_RE = re.compile(
    r"^##\s+[vV]?(?P<version>\d+\.\d+\.\d+)(?:\s|$)"
)
_RELEASE_HEADING_RE = re.compile(
    r"^##\s+v(?P<version>\d+\.\d+\.\d+)\s+-\s+(?P<date>\d{4}-\d{2}-\d{2})\s*$"
)
_UNRELEASED_TITLES = {"未发布", "Unreleased", "unreleased"}
_URL_IN_TEXT_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s'\"<>]+")
_URL_TRAILING_PUNCTUATION = ".,;:!?)]}"
_SENSITIVE_QUERY_KEYWORDS = (
    "token",
    "secret",
    "password",
    "passwd",
    "signature",
    "credential",
)
_SENSITIVE_QUERY_KEYS = {"key", "api_key", "apikey", "auth", "authorization", "sig"}


class ReleaseError(RuntimeError):
    """发版前置条件或执行步骤失败。"""


def normalize_version(raw: str) -> str:
    """去掉可选的 v 前缀并校验 X.Y.Z 版本格式。"""
    version = raw.strip()
    if version[:1] in {"v", "V"}:
        version = version[1:]
    if not _VERSION_RE.fullmatch(version):
        raise ReleaseError(f"版本号格式应为 X.Y.Z：{raw!r}")
    return version


def ensure_version_increases(new_version: str, current_version: str) -> None:
    """确认新版本号严格大于当前版本号。"""
    new_key = _version_key(normalize_version(new_version))
    current_key = _version_key(normalize_version(current_version))
    if new_key <= current_key:
        raise ReleaseError(
            f"新版本号 {new_version} 必须大于当前版本号 {current_version}"
        )


def read_pyproject_version(text: str) -> str:
    """从 pyproject.toml 文本中读取 [project].version。"""
    try:
        data = tomllib.loads(text)
        version = data["project"]["version"]
    except (KeyError, TypeError, tomllib.TOMLDecodeError) as exc:
        raise ReleaseError("无法从 pyproject.toml 读取 [project].version") from exc
    if not isinstance(version, str):
        raise ReleaseError("pyproject.toml 的 [project].version 必须是字符串")
    return version


def update_pyproject_version(text: str, version: str) -> str:
    """只替换 pyproject.toml 中 [project] 下的 version 赋值。"""
    normalized = normalize_version(version)
    lines = text.splitlines(keepends=True)
    in_project = False
    replaced = False

    for index, raw_line in enumerate(lines):
        line = raw_line.rstrip("\r\n")
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_project = stripped == "[project]"
            continue
        if not in_project:
            continue

        match = _PYPROJECT_VERSION_LINE_RE.match(line)
        if not match:
            continue
        if replaced:
            raise ReleaseError("pyproject.toml 的 [project] 中存在多个 version 字段")

        new_line = (
            f"{match.group('prefix')}{match.group('quote')}{normalized}"
            f"{match.group('quote')}{match.group('suffix')}"
        )
        line_ending = raw_line[len(line) :]
        lines[index] = new_line + line_ending
        replaced = True

    if not replaced:
        raise ReleaseError("pyproject.toml 的 [project] 中未找到 version 字段")

    result = "".join(lines)
    if read_pyproject_version(result) != normalized:
        raise ReleaseError("更新 pyproject.toml 的版本号失败")
    return result


def promote_unreleased(
    markdown: str,
    version: str,
    release_date: date | None = None,
) -> str:
    """把「未发布」固化为指定版本，并在其上方插入新的空「未发布」小节。"""
    normalized = normalize_version(version)
    released_on = release_date or date.today()
    lines = markdown.splitlines(keepends=True)

    if _find_version_heading_indices(lines, normalized):
        raise ReleaseError(f"CHANGELOG.md 已存在 v{normalized} 的版本小节")

    unreleased_index = _find_unreleased_index(lines)
    if not _section_has_categorized_items(lines, unreleased_index):
        raise ReleaseError("CHANGELOG.md 的「未发布」小节没有可发布的条目")

    line_ending = "\r\n" if lines[unreleased_index].endswith("\r\n") else "\n"
    lines[unreleased_index] = (
        f"## v{normalized} - {released_on.isoformat()}{line_ending}"
    )
    lines[unreleased_index:unreleased_index] = [
        f"## 未发布{line_ending}",
        line_ending,
    ]

    result = "".join(lines)
    validate_release_changelog(result, normalized)
    return result


def validate_release_changelog(markdown: str, version: str) -> None:
    """校验 CHANGELOG.md 中存在非空的目标版本小节。"""
    normalized = normalize_version(version)
    lines = markdown.splitlines(keepends=True)
    heading_indices = _find_version_heading_indices(lines, normalized)
    if not heading_indices:
        raise ReleaseError(f"CHANGELOG.md 缺少 v{normalized} 的版本小节")
    if len(heading_indices) > 1:
        raise ReleaseError(f"CHANGELOG.md 存在多个 v{normalized} 的版本小节")

    index = heading_indices[0]
    heading = lines[index].rstrip("\r\n")
    match = _RELEASE_HEADING_RE.match(heading)
    if not match:
        raise ReleaseError(
            f"CHANGELOG.md 的 v{normalized} 标题格式应为 `## vX.Y.Z - YYYY-MM-DD`"
        )
    try:
        date.fromisoformat(match.group("date"))
    except ValueError as exc:
        raise ReleaseError(
            f"CHANGELOG.md 的 v{normalized} 发布日期不合法：{match.group('date')}"
        ) from exc
    if not _section_has_categorized_items(lines, index):
        raise ReleaseError(f"CHANGELOG.md 的 v{normalized} 小节没有条目")


def validate_release_metadata(
    pyproject_text: str,
    changelog_text: str,
    version: str,
) -> None:
    """校验 pyproject.toml 与 CHANGELOG.md 都包含目标版本。"""
    normalized = normalize_version(version)
    current_version = read_pyproject_version(pyproject_text)
    if current_version != normalized:
        raise ReleaseError(
            f"pyproject.toml 的版本号 ({current_version}) 与目标版本"
            f" ({normalized}) 不一致"
        )
    validate_release_changelog(changelog_text, normalized)


def check_release(version: str, root: Path = PROJECT_ROOT) -> None:
    """只校验 pyproject.toml 与 CHANGELOG.md，不修改任何文件。"""
    normalized = normalize_version(version)
    pyproject_text = _read_file(root / "pyproject.toml", label="pyproject.toml")
    changelog_text = _read_file(root / "CHANGELOG.md", label="CHANGELOG.md")
    validate_release_metadata(pyproject_text, changelog_text, normalized)


def execute_release(
    version: str,
    root: Path = PROJECT_ROOT,
    *,
    remote: str | None = None,
    dry_run: bool = False,
    today: date | None = None,
) -> None:
    """按发版流程修改版本与更新日志并完成提交、打标签和推送。

    Args:
        version: 目标版本号。
        root: 仓库根目录。
        remote: 目标 git remote 名称；不传时交互选择并确认。
        dry_run: 是否只预览，不修改文件、不推送。
        today: 覆盖更新日志发布日期，默认使用当天日期。
    """
    normalized = normalize_version(version)
    released_on = today or date.today()
    pyproject_path = root / "pyproject.toml"
    changelog_path = root / "CHANGELOG.md"

    pyproject_text = _read_file(pyproject_path, label="pyproject.toml")
    changelog_text = _read_file(changelog_path, label="CHANGELOG.md")
    current_version = read_pyproject_version(pyproject_text)
    ensure_version_increases(normalized, current_version)

    new_pyproject = update_pyproject_version(pyproject_text, normalized)
    new_changelog = promote_unreleased(changelog_text, normalized, released_on)
    _ensure_local_release_preconditions(normalized, root)
    target_remote = _select_release_remote(
        root,
        remote,
        version=normalized,
    )
    if not dry_run:
        _ensure_remote_release_preconditions(normalized, root, target_remote)

    if dry_run:
        print(f"将更新 pyproject.toml：{current_version} -> {normalized}")
        print(f"将整理 CHANGELOG.md：## 未发布 -> ## v{normalized} - {released_on}")
        print(
            f"将执行 uv sync、git commit、git tag，并向 remote {target_remote} 推送 "
            f"{RELEASE_BRANCH} 与 tag v{normalized}"
            "（--dry-run 未写入，也未校验远端同步与远端 tag）"
        )
        return

    tag = f"v{normalized}"
    original_head = _run_git(root, ["rev-parse", "HEAD"]).stdout.strip()
    uv_lock_path = root / "uv.lock"
    snapshots: list[tuple[Path, str | None, str]] = [
        (pyproject_path, pyproject_text, "pyproject.toml"),
        (changelog_path, changelog_text, "CHANGELOG.md"),
        (uv_lock_path, _read_optional_file(uv_lock_path, label="uv.lock"), "uv.lock"),
    ]
    git_touched = False
    tagged = False
    release_commit: str | None = None
    push_attempted = False
    try:
        _write_file(pyproject_path, new_pyproject, label="pyproject.toml")
        _run_uv_sync(root)
        _write_file(changelog_path, new_changelog, label="CHANGELOG.md")
        git_touched = True
        _run_git(
            root,
            ["add", "--", "pyproject.toml", "uv.lock", "CHANGELOG.md"],
        )
        _run_git(root, ["commit", "-m", f"chore: release {normalized}"])
        release_commit = _run_git(root, ["rev-parse", "HEAD"]).stdout.strip()
        _run_git(root, ["tag", tag])
        tagged = True
        push_attempted = True
        _run_git(
            root,
            [
                "push",
                "--atomic",
                target_remote,
                f"HEAD:refs/heads/{RELEASE_BRANCH}",
                f"refs/tags/{tag}",
            ],
        )
    except BaseException as exc:
        if push_attempted and (
            release_commit is None
            or not _remote_push_confirmed_absent(
                root, target_remote, tag, release_commit
            )
        ):
            raise ReleaseError(
                "无法确认推送是否已在远端生效，已保留本地提交与 tag；"
                "请先检查远端引用，确认未发布后再手动清理"
            ) from exc
        try:
            rollback_problems = _rollback_release(
                root,
                original_head=original_head,
                release_commit=release_commit,
                tag=tag,
                tagged=tagged,
                git_touched=git_touched,
                snapshots=snapshots,
            )
        except Exception as rollback_exc:
            rollback_problems = [_redact_text(f"回滚执行异常：{rollback_exc}")]
        if rollback_problems:
            raise ReleaseError(
                f"{_redact_text(str(exc))}\n回滚未完全成功：\n"
                + "\n".join(rollback_problems)
            ) from exc
        raise
    print(
        f"已向 remote {target_remote} 推送 v{normalized}，tag 将触发构建与发布工作流。"
    )


def main(argv: Sequence[str] | None = None) -> int:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="一条命令完成发版")
    parser.add_argument("version", help="目标版本号，例如 1.6.0")
    parser.add_argument(
        "--remote",
        help="目标 git remote 名称（如 origin、upstream）；不指定时交互选择并确认",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只检查并打印将要执行的步骤，不修改文件，也不校验远端同步与远端 tag",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="只校验 pyproject.toml 与 CHANGELOG.md 的版本信息",
    )
    args = parser.parse_args(argv)

    try:
        if args.check:
            if args.dry_run:
                raise ReleaseError("--check 不能与 --dry-run 同时使用")
            check_release(args.version)
            print(f"发版元数据校验通过：v{normalize_version(args.version)}")
            return 0

        execute_release(args.version, remote=args.remote, dry_run=args.dry_run)
    except ReleaseError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    return 0


def _version_key(version: str) -> tuple[int, int, int]:
    """把已校验的 X.Y.Z 版本转换为可比较的元组。"""
    major, minor, patch = version.split(".")
    return int(major), int(minor), int(patch)


def _find_unreleased_index(lines: list[str]) -> int:
    """找到唯一的未发布小节，并要求它位于所有版本小节之前。"""
    matches: list[int] = []
    for index, raw_line in enumerate(lines):
        match = _H2_HEADING_RE.match(raw_line.rstrip("\r\n"))
        if match and match.group("title") in _UNRELEASED_TITLES:
            matches.append(index)

    if not matches:
        raise ReleaseError("CHANGELOG.md 缺少「## 未发布」小节")
    if len(matches) > 1:
        raise ReleaseError("CHANGELOG.md 中存在多个未发布小节")

    unreleased_index = matches[0]
    for raw_line in lines[:unreleased_index]:
        if _H2_HEADING_RE.match(raw_line.rstrip("\r\n")):
            raise ReleaseError("「未发布」小节必须是 CHANGELOG.md 的第一个二级标题")
    return unreleased_index


def _find_version_heading_indices(lines: list[str], version: str) -> list[int]:
    """返回标题中版本号等于目标版本的所有二级标题行号。"""
    indices: list[int] = []
    for index, raw_line in enumerate(lines):
        match = _VERSION_HEADING_PREFIX_RE.match(raw_line.rstrip("\r\n"))
        if match and match.group("version") == version:
            indices.append(index)
    return indices


def _section_has_categorized_items(lines: list[str], heading_index: int) -> bool:
    """判断二级标题下是否有位于三级分类中的列表条目。"""
    in_category = False
    for raw_line in lines[heading_index + 1 :]:
        line = raw_line.rstrip("\r\n").strip()
        if not line:
            continue
        if _H2_HEADING_RE.match(line):
            break
        if _H3_HEADING_RE.match(line):
            in_category = True
            continue
        if in_category and line.startswith("- "):
            return True
    return False


def _ensure_local_release_preconditions(version: str, root: Path) -> None:
    """检查当前分支、工作区、uv 与本地目标 tag。"""
    branch = _run_git(root, ["branch", "--show-current"]).stdout.strip()
    if branch != RELEASE_BRANCH:
        raise ReleaseError(
            f"请在 {RELEASE_BRANCH} 分支发版，当前分支为 {branch or '未知'}"
        )

    status = _run_git(root, ["status", "--porcelain"]).stdout
    if status.strip():
        raise ReleaseError("工作区不干净，请先提交或暂存所有改动")

    if _find_uv_path() is None:
        raise ReleaseError("未找到 uv 命令，无法执行 uv sync")

    tag = f"v{version}"
    if _run_git(root, ["tag", "--list", tag]).stdout.strip():
        raise ReleaseError(f"本地已存在 tag {tag}")


def _ensure_remote_release_preconditions(
    version: str,
    root: Path,
    remote: str,
) -> None:
    """检查目标 remote 的 dev 与本地一致，且远端没有目标 tag。"""
    tag = f"v{version}"
    fetch_urls = _get_remote_urls(root, remote, push=False)
    push_urls = _get_remote_urls(root, remote, push=True)
    if fetch_urls != push_urls:
        raise ReleaseError(
            f"remote {remote} 的 fetch 地址与 push 地址不一致，无法确定预检目标；"
            "请统一 remote 地址后再发版"
        )
    _run_git(root, ["fetch", remote, RELEASE_BRANCH])
    local_head = _run_git(root, ["rev-parse", "HEAD"]).stdout.strip()
    remote_head = _run_git(root, ["rev-parse", "FETCH_HEAD"]).stdout.strip()
    if local_head != remote_head:
        raise ReleaseError(
            f"本地 {RELEASE_BRANCH} 与远端 {remote}/{RELEASE_BRANCH} 不一致，"
            "请先同步后再发版"
        )

    remote_tag = _run_git(
        root,
        [
            "ls-remote",
            "--tags",
            remote,
            f"refs/tags/{tag}",
        ],
    ).stdout.strip()
    if remote_tag:
        raise ReleaseError(f"远端 {remote} 已存在 tag {tag}")


def _select_release_remote(
    root: Path,
    remote: str | None,
    *,
    version: str,
) -> str:
    """确定目标 remote；未显式指定时在交互终端中确认。"""
    remote_names = _list_remote_names(root)

    if remote is not None:
        if remote not in remote_names:
            available = "、".join(remote_names) or "无"
            raise ReleaseError(
                f"未找到 remote {remote!r}；当前可用 remote：{available}"
            )
        selected = remote
    elif not remote_names:
        raise ReleaseError("当前仓库没有配置任何 git remote，无法发版")
    elif len(remote_names) == 1:
        selected = remote_names[0]
    else:
        selected = _prompt_for_remote(root, remote_names)

    push_url = _get_remote_push_url(root, selected)
    print(f"目标 remote：{selected}（{_redact_remote_url(push_url)}）")
    print(f"目标分支：{RELEASE_BRANCH}；tag：v{version}")

    if remote is None:
        answer = _prompt_user("确认继续？[y/N]：").strip().lower()
        if answer not in {"y", "yes", "是"}:
            raise ReleaseError("已取消发版")

    return selected


def _prompt_for_remote(root: Path, remote_names: Sequence[str]) -> str:
    """列出可用 remote，循环读取用户输入的目标名称。"""
    print("可用 remote：")
    for name in remote_names:
        print(f"  {name}  {_redact_remote_url(_get_remote_push_url(root, name))}")

    while True:
        answer = _prompt_user("请输入目标 remote（直接回车取消）：").strip()
        if not answer:
            raise ReleaseError("已取消发版")
        if answer in remote_names:
            return answer
        print(f"未找到 remote {answer!r}，请重新输入。")


def _prompt_user(prompt: str) -> str:
    """从交互终端读取输入；非交互环境直接报错。"""
    if not sys.stdin.isatty():
        raise ReleaseError("当前不是交互终端，请使用 --remote <名称> 指定目标 remote")
    try:
        return input(prompt)
    except EOFError as exc:
        raise ReleaseError(
            "无法读取交互输入，请使用 --remote <名称> 指定目标 remote"
        ) from exc


def _list_remote_names(root: Path) -> list[str]:
    """返回按名称排序的 git remote 列表。"""
    output = _run_git(root, ["remote"]).stdout
    return sorted(name.strip() for name in output.splitlines() if name.strip())


def _get_remote_push_url(root: Path, remote: str) -> str:
    """读取 remote 实际使用的 push 地址。"""
    return _run_git(root, ["remote", "get-url", "--push", remote]).stdout.strip()


def _is_sensitive_query_key(key: str) -> bool:
    """判断 query 参数名是否可能携带凭据。"""
    normalized = key.lower()
    return normalized in _SENSITIVE_QUERY_KEYS or any(
        keyword in normalized for keyword in _SENSITIVE_QUERY_KEYWORDS
    )


def _redact_query(query: str) -> str:
    """遮蔽 query 中敏感参数的值，其余参数保持原样。"""
    if not query:
        return query
    redacted_parts: list[str] = []
    for part in query.split("&"):
        raw_key, separator, _raw_value = part.partition("=")
        if separator and _is_sensitive_query_key(unquote_plus(raw_key)):
            redacted_parts.append(f"{raw_key}=***")
        else:
            redacted_parts.append(part)
    return "&".join(redacted_parts)


def _redact_remote_url(url: str) -> str:
    """遮蔽 URL 中嵌入的用户名、密码、访问令牌与敏感 query 参数。"""
    if "://" not in url:
        return url
    parts = urlsplit(url)
    netloc = parts.netloc
    if "@" in netloc:
        netloc = f"***@{netloc.rsplit('@', 1)[1]}"
    query = _redact_query(parts.query)
    if netloc == parts.netloc and query == parts.query:
        return url
    return urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))


def _redact_text(text: str) -> str:
    """遮蔽报错文本中 URL 的凭据，保留其余诊断信息。"""

    def replace_url(match: re.Match[str]) -> str:
        url = match.group(0)
        suffix = ""
        while url and url[-1] in _URL_TRAILING_PUNCTUATION:
            suffix = url[-1] + suffix
            url = url[:-1]
        return f"{_redact_remote_url(url)}{suffix}"

    return _URL_IN_TEXT_RE.sub(replace_url, text)


def _run_git(
    root: Path,
    args: Sequence[str],
    *,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """在项目根目录执行 git 并捕获输出。"""
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise ReleaseError(_redact_text(f"无法执行 git：{exc}")) from exc

    if check and result.returncode != 0:
        command = _redact_text("git " + " ".join(args))
        details = _redact_text(
            "\n".join(
                part for part in (result.stdout.strip(), result.stderr.strip()) if part
            )
        )
        raise ReleaseError(f"执行 `{command}` 失败。\n{details}")
    return result


def _remote_push_confirmed_absent(
    root: Path,
    remote: str,
    tag: str,
    release_commit: str,
) -> bool:
    """确认远端没有本次发版的提交或 tag；查询失败时返回 False。"""
    try:
        result = _run_git(
            root,
            [
                "ls-remote",
                remote,
                f"refs/heads/{RELEASE_BRANCH}",
                f"refs/tags/{tag}",
                f"refs/tags/{tag}^{{}}",
            ],
            check=False,
        )
    except ReleaseError:
        return False
    if result.returncode != 0:
        return False

    remote_refs: dict[str, str] = {}
    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 2:
            remote_refs[parts[1].strip()] = parts[0].strip()
    branch_head = remote_refs.get(f"refs/heads/{RELEASE_BRANCH}")
    tag_refs = {
        remote_refs.get(f"refs/tags/{tag}"),
        remote_refs.get(f"refs/tags/{tag}^{{}}"),
    }
    return branch_head != release_commit and release_commit not in tag_refs


def _get_remote_urls(
    root: Path,
    remote: str,
    *,
    push: bool,
) -> list[str]:
    """读取 remote 的全部 fetch 或 push 地址。"""
    args = ["remote", "get-url", "--all"]
    if push:
        args = ["remote", "get-url", "--push", "--all"]
    output = _run_git(root, [*args, remote]).stdout
    return [url.strip() for url in output.splitlines() if url.strip()]


def _run_uv_sync(root: Path) -> None:
    """在项目根目录执行 uv sync，同步 uv.lock 与本地环境。"""
    uv_path = _find_uv_path()
    if uv_path is None:
        raise ReleaseError("未找到 uv 命令，无法同步 uv.lock")
    try:
        result = subprocess.run([uv_path, "sync"], cwd=root, check=False)
    except OSError as exc:
        raise ReleaseError(f"无法执行 uv sync：{exc}") from exc
    if result.returncode != 0:
        raise ReleaseError("uv sync 失败")


def _find_uv_path() -> str | None:
    """返回可执行的 uv 路径；找不到时返回 None。"""
    return shutil.which("uv")


def _rollback_release(
    root: Path,
    *,
    original_head: str,
    release_commit: str | None,
    tag: str,
    tagged: bool,
    git_touched: bool,
    snapshots: Sequence[tuple[Path, str | None, str]],
) -> list[str]:
    """撤销本轮发版产生的本地 tag、提交与文件改动，返回未清理的问题。"""
    problems: list[str] = []
    if tagged:
        result = _run_git(root, ["tag", "-d", tag], check=False)
        if result.returncode != 0:
            details = _redact_text((result.stderr or result.stdout).strip())
            problems.append(f"删除本地 tag {tag} 失败：{details or '未知错误'}")

    files_restorable = True
    if git_touched:
        current_head_result = _run_git(root, ["rev-parse", "HEAD"], check=False)
        current_head = current_head_result.stdout.strip()
        expected_heads = {original_head}
        if release_commit:
            expected_heads.add(release_commit)
        if current_head_result.returncode != 0 or current_head not in expected_heads:
            problems.append(
                "无法确认当前 HEAD 仍是本轮发版提交，未自动回滚，请人工检查"
            )
            files_restorable = False
        else:
            reset_result = _run_git(
                root, ["reset", "--hard", original_head], check=False
            )
            if reset_result.returncode != 0:
                details = _redact_text(
                    (reset_result.stderr or reset_result.stdout).strip()
                )
                problems.append(f"git reset 回滚本地提交失败：{details or '未知错误'}")
                files_restorable = False

    if files_restorable:
        for path, content, label in snapshots:
            try:
                if content is None:
                    path.unlink(missing_ok=True)
                else:
                    _write_file(path, content, label=label)
            except (OSError, ReleaseError) as exc:
                problems.append(f"恢复 {label} 失败：{exc}")
    return problems


def _read_optional_file(path: Path, *, label: str) -> str | None:
    """读取可选文件；文件不存在时返回 None。"""
    if not path.exists():
        return None
    return _read_file(path, label=label)


def _read_file(path: Path, *, label: str) -> str:
    """按原样读取 UTF-8 文本，保留换行符。"""
    try:
        with path.open("r", encoding="utf-8", newline="") as file:
            return file.read()
    except (OSError, UnicodeError) as exc:
        raise ReleaseError(f"读取 {label} 失败：{exc}") from exc


def _write_file(path: Path, content: str, *, label: str) -> None:
    """按原样写入 UTF-8 文本，保留换行符。"""
    try:
        with path.open("w", encoding="utf-8", newline="") as file:
            file.write(content)
    except (OSError, UnicodeError) as exc:
        raise ReleaseError(f"写入 {label} 失败：{exc}") from exc


if __name__ == "__main__":
    raise SystemExit(main())
