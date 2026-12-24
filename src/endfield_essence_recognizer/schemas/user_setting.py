from __future__ import annotations

from enum import StrEnum
from typing import Any, ClassVar
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator

from endfield_essence_recognizer.updater.mirrors import MIRRORS
from endfield_essence_recognizer.updater.sources import (
    DEFAULT_UPDATE_FLOW,
    LEGACY_FLOW_ALIASES,
    YITULIU_FLOW,
    normalize_update_flow,
)


class Action(StrEnum):
    KEEP = "keep"
    LOCK = "lock"
    DEPRECATE = "deprecate"
    UNLOCK = "unlock"
    UNDEPRECATE = "undeprecate"
    UNLOCK_AND_UNDEPRECATE = "unlock_and_undeprecate"
    DEPRECATE_IF_NOT_LOCKED = "deprecate_if_not_locked"
    LOCK_IF_NOT_DEPRECATED = "lock_if_not_deprecated"
    DEPRECATE_IF_MISSING_STATS = "deprecate_if_missing_stats"


class NonFiveStarBehavior(StrEnum):
    """Enumeration of behaviors for non-5-star essences.

    5-star 即高纯基质（黄色），非5-star即非高纯基质。
    """

    PROCESS = "process"
    """Process non-5-star essences normally according to other rules."""

    SKIP = "skip"
    """Skip any operations on non-5-star essences."""

    STOP = "stop"
    """Stop the current scan when a non-5-star essence is encountered."""

    HIGH_LEVEL_ONLY = "high_level_only"
    """仅对非无瑕基质进行高等级属性词条判定，不判定武器匹配。"""


class TreasureMatchMode(StrEnum):
    """How configured treasure conditions are matched."""

    ONLY = "only"
    """Only configured slots are checked; unconfigured slots are ignored."""

    ALL = "all"
    """All three slots must be configured and matched."""

    ANY = "any"
    """Any configured slot can match."""

    SUM = "sum"
    """三项词条按设定方式折算后达到阈值即匹配（仅用于高等级属性判定）。"""


class SumMode(StrEnum):
    """「三项相加」模式如何折算三个词条的整体水平。

    单个词条的判定（仅/和/或）看的是各自等级，只有相加模式需要把三个词条
    合成为一个整体水平，因此才需要选择折算方式。
    """

    LEVEL = "level"
    """按等级直接相加（+1~+6 计作 1~6），三项合计 3~18。"""

    WEIGHTED = "weighted"
    """按升级难度加权的概率和值（+1=0、+2=1.67、+3=5.83、+4=15.01、
    +5=35.01、+6=72.04；技能 +2=9.17、+3=32.98），三项合计 0~216。
    同类型多词条会各自按所属类型计分（非技能词条可到 +6），因此三个
    非技能词条 +6/+6/+6 是可达最高分，而不是一个技能 +3 的 177。"""

    GREASE = "grease"
    """按从 1 级升到该等级所需的冷却脂总量折算（+1=0、+2=30、+3=90、
    +4=210、+5=460、+6=910；技能 +2=120、+3=420），三项合计 0~2730。
    同类型多词条会各自按所属类型计分，三个非技能词条 +6/+6/+6 是
    可达最高消耗，而不是一个技能 +3 的 2240。"""


class SameTypeGroupMode(StrEnum):
    """同类型宝藏基质的分组方式。"""

    BY_STAT = "by_stat"
    """按三个词条名称分组（属性组合相同即为同类型）。"""

    BY_WEAPON = "by_weapon"
    """按武器分组（每把武器独立计数，相同属性组合的不同武器互不影响）。"""


class KeepBestMode(StrEnum):
    """留大弃小策略中，等级比较的方式。"""

    SEQUENTIAL = "sequential"
    """依次比对：从左到右逐维度比较 A → B → C。"""

    SUM = "sum"
    """和值比对：比较三个词条等级之和 A + B + C。"""

    GREASE = "grease"
    """冷却脂消耗：按从 1 级升到该等级所需的冷却脂总量比较（1/1/1 视作 0）。"""

    WEIGHTED_SUM = "weighted_sum"
    """概率和值：按升级难度加权比较（等级越高越难升，权重越大）。"""


class CleanupTriggerMode(StrEnum):
    """冗余清理（实验性）的触发时机。"""

    SCAN_COMPLETE = "scan_complete"
    """仅在扫描到尾页（自然完成）时清理。"""

    ALWAYS = "always"
    """所有情况下均清理（含手动停止扫描）。"""


class WindowSizeMode(StrEnum):
    """启动时采用哪种窗口大小。"""

    DEFAULT = "default"
    """固定使用默认尺寸（1600×900）。"""

    CUSTOM = "custom"
    """使用 `window_width` / `window_height` 指定的尺寸。"""

    REMEMBER = "remember"
    """恢复上次关闭前手动缩放的大小。"""


_WINDOW_SIZE_MODES = frozenset(mode.value for mode in WindowSizeMode)


# 窗口尺寸的允许范围：既是配置字段的取值范围，也是窗口尺寸写回前的钳制依据。
WINDOW_WIDTH_MIN, WINDOW_WIDTH_MAX = 400, 10000
WINDOW_HEIGHT_MIN, WINDOW_HEIGHT_MAX = 300, 10000
DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT = 1600, 900


def clamp_window_size(width: Any, height: Any) -> tuple[int, int]:
    """把窗口宽高钳制到允许范围，类型不符的一维回落到默认值。

    启动读盘、窗口关闭写回、配置字段归一化都走这里，保证三处对「合法尺寸」的
    理解一致。

    Args:
        width: 待规范化的宽度，来源可能是配置 JSON 或窗口实测值。
        height: 待规范化的高度。

    Returns:
        (width, height) 落在允许范围内的整数尺寸。
    """
    return (
        _clamp_window_dimension(
            width, WINDOW_WIDTH_MIN, WINDOW_WIDTH_MAX, DEFAULT_WINDOW_WIDTH
        ),
        _clamp_window_dimension(
            height, WINDOW_HEIGHT_MIN, WINDOW_HEIGHT_MAX, DEFAULT_WINDOW_HEIGHT
        ),
    )


def _clamp_window_dimension(
    value: Any, minimum: int, maximum: int, fallback: int
) -> int:
    """钳制单个维度；`bool` 是 `int` 的子类，需要单独排除。"""
    if not isinstance(value, int) or isinstance(value, bool):
        return fallback
    return max(minimum, min(maximum, value))


class EssenceStats(BaseModel):
    """自定义宝藏基质属性组合，支持可选的显示名称。"""

    id: str = ""
    """稳定标识符，创建时生成后不再变化。

    宝藏基质在 profile 中以 `custom:{id}` 的形式被引用。用列表下标做标识会
    让每次删除都必须重写所有下游引用，稍有遗漏就造成数据错位；空字符串表示
    尚未分配（旧配置），由 `UserSettingManager` 在加载时补齐。
    """
    name: str = ""
    """自定义显示名称，用于武器总览页面展示。"""
    attribute: str | None = None
    """基础属性 ID，None 表示不限制。"""
    secondary: str | None = None
    """附加属性 ID，None 表示不限制。"""
    skill: str | None = None
    """技能属性 ID，None 表示不限制。"""
    no_prompt_switch: bool = False
    """勾选"不再提示"后为 True，跳过对该自定义基质与内置武器的重合检查。"""


class UserSetting(BaseModel):
    _VERSION: ClassVar[int] = 12

    version: int = _VERSION

    trash_weapon_ids: list[str] = []
    treasure_essence_stats: list[EssenceStats] = []
    treasure_essence_match_mode: TreasureMatchMode = TreasureMatchMode.ALL

    treasure_action: Action = Action.LOCK
    trash_action: Action = Action.UNLOCK

    non_five_star_behavior: NonFiveStarBehavior = NonFiveStarBehavior.PROCESS
    """如何处理非高纯基质：正常处理或直接跳过。"""

    high_level_treasure_enabled: bool = False
    """是否启用高等级基质属性词条判定为宝藏"""
    high_level_treasure_attribute_threshold: int = Field(default=3, ge=1, le=6)
    """高等级基础属性词条的等级阈值（+1~+6）"""
    high_level_treasure_secondary_threshold: int = Field(default=3, ge=1, le=6)
    """高等级附加属性词条的等级阈值（+1~+6）"""
    high_level_treasure_skill_threshold: int = Field(default=3, ge=1, le=3)
    """高等级技能属性词条的等级阈值（+1~+3）"""
    high_level_treasure_match_mode: TreasureMatchMode = TreasureMatchMode.ANY
    """高等级属性词条的匹配方式：仅/和/或/三项相加。"""
    high_level_treasure_sum_threshold: int = Field(default=6, ge=3, le=18)
    """三项相加模式下，三个词条等级之和的阈值（3~18）。

    上限 18 对应三个非技能词条 +6/+6/+6；同类型多词条允许存在，不能再按
    「基础 +6、附加 +6、技能 +3」的 15 作为上限。
    """
    high_level_treasure_sum_mode: SumMode = SumMode.LEVEL
    """「三项相加」的折算方式：等级相加 / 概率和值 / 冷却脂消耗。"""
    high_level_treasure_sum_weighted_threshold: int = Field(default=12, ge=0, le=216)
    """概率和值模式下的阈值（默认 12 ≈ +2/+2/+2，与等级和默认 6 同档）。

    上限 216 是三项可达的最高分（三个非技能词条 +6/+6/+6 ≈ 216.13）；同类型
    多词条允许存在，不能再按一个技能词条上限 +3 的 177 算。设得更高则永远
    达不到，会让该模式下所有基质都判为养成材料；下限 0 对应三项全为 +1 的
    0 分。
    """
    high_level_treasure_sum_grease_threshold: int = Field(default=180, ge=0, le=2730)
    """冷却脂消耗模式下的阈值（默认 180 ≈ +2/+2/+2，与等级和默认 6 同档）。

    上限 2730 是三项可达的最高消耗（三个非技能词条 +6 = 910+910+910）；同类型
    多词条允许存在，不能再按一个技能词条上限 +3 的 2240 算。下限 0 对应三项
    全为 +1 的 0 分。
    """
    high_level_treasure_only_check_attribute: bool = True
    """仅模式下是否检查基础属性槽位"""
    high_level_treasure_only_check_secondary: bool = True
    """仅模式下是否检查附加属性槽位"""
    high_level_treasure_only_check_skill: bool = True
    """仅模式下是否检查技能属性槽位"""
    high_level_treasure_only_require_all_entries: bool = False
    """「仅」模式下同类型出现多个词条时，是否要求全部达标。

    未使用预刻券时，基质本身就可能出现两个及以上的同类型词条。关闭时（默认）
    该类型只要有一个词条达到阈值即通过；开启时同类型的每个词条都必须达标。
    """
    high_level_treasure_only_require_all_stat_types: bool = False
    """「仅」模式下是否要求基础 / 附加 / 技能三种属性类型齐全。

    关闭时（默认）只要求勾选的类型存在且达标；开启时还要求三种属性类型
    都出现，未勾选的类型只要求存在，不要求达标。
    """
    high_level_treasure_any_require_all_stat_types: bool = False
    """「或」模式下是否要求基础 / 附加 / 技能三种属性类型齐全。

    关闭时（默认）任一识别到的词条达到阈值即可；开启时三种属性类型都出现
    且至少一项达到阈值才通过。
    """
    high_level_treasure_sum_require_all_stat_types: bool = False
    """「三项相加」模式下是否要求基础 / 附加 / 技能三种属性类型齐全。

    关闭时（默认）累加已识别类型的词条；开启时三种属性类型都出现且累加
    达到阈值才通过。
    """

    # 非无瑕基质专用的高等级判定设置
    non_five_star_separate_high_level_settings: bool = False
    """是否为非无瑕基质启用独立的高等级属性词条判定设置"""
    non_five_star_high_level_attribute_threshold: int = Field(default=3, ge=1, le=6)
    """非无瑕基质高等级基础属性词条的等级阈值（+1~+6）"""
    non_five_star_high_level_secondary_threshold: int = Field(default=3, ge=1, le=6)
    """非无瑕基质高等级附加属性词条的等级阈值（+1~+6）"""
    non_five_star_high_level_skill_threshold: int = Field(default=3, ge=1, le=3)
    """非无瑕基质高等级技能属性词条的等级阈值（+1~+3）"""
    non_five_star_high_level_match_mode: TreasureMatchMode = TreasureMatchMode.ANY
    """非无瑕基质高等级属性词条的匹配方式：仅/和/或/三项相加。"""
    non_five_star_high_level_sum_threshold: int = Field(default=6, ge=3, le=18)
    """非无瑕基质三项相加模式下，三个词条等级之和的阈值（3~18）。"""
    non_five_star_high_level_sum_mode: SumMode = SumMode.LEVEL
    """非无瑕基质「三项相加」的折算方式。"""
    non_five_star_high_level_sum_weighted_threshold: int = Field(
        default=12, ge=0, le=216
    )
    """非无瑕基质概率和值模式下的阈值（默认 12 ≈ +2/+2/+2，上限 216）。"""
    non_five_star_high_level_sum_grease_threshold: int = Field(
        default=180, ge=0, le=2730
    )
    """非无瑕基质冷却脂消耗模式下的阈值（默认 180 ≈ +2/+2/+2，上限 2730）。"""
    non_five_star_high_level_only_check_attribute: bool = True
    """非无瑕基质仅模式下是否检查基础属性槽位"""
    non_five_star_high_level_only_check_secondary: bool = True
    """非无瑕基质仅模式下是否检查附加属性槽位"""
    non_five_star_high_level_only_check_skill: bool = True
    """非无瑕基质仅模式下是否检查技能属性槽位"""
    non_five_star_high_level_only_require_all_entries: bool = False
    """非无瑕基质「仅」模式下同类型出现多个词条时，是否要求全部达标。"""
    non_five_star_high_level_only_require_all_stat_types: bool = False
    """非无瑕基质「仅」模式下是否要求三种属性类型齐全。"""
    non_five_star_high_level_any_require_all_stat_types: bool = False
    """非无瑕基质「或」模式下是否要求三种属性类型齐全。"""
    non_five_star_high_level_sum_require_all_stat_types: bool = False
    """非无瑕基质「三项相加」模式下是否要求三种属性类型齐全。"""

    same_type_treasure_limit_enabled: bool = True
    """是否启用同类型宝藏基质数量上限。"""
    same_type_treasure_limit: int = Field(default=1, ge=1, le=999)
    """每类宝藏基质允许保留的数量上限；超过后视为养成材料。"""

    same_type_group_mode: SameTypeGroupMode = SameTypeGroupMode.BY_WEAPON
    """同类型宝藏基质的分组方式：按基质划分 / 按武器划分。"""

    same_type_keep_best: bool = True
    """启用留大弃小策略：同类型中保留等级更高的基质，等级更低的视为养成材料。"""

    same_type_non_downgrade_filter: bool = True
    """按武器划分时，过滤掉无法升级任何匹配武器已有基质的矩阵（非降级原则）。
    启用后，基质各维度等级必须 >= 武器当前等级才会被保留，否则视为养成材料。
    """

    same_type_keep_best_mode: KeepBestMode = KeepBestMode.SUM
    """留大弃小策略中等级比较的方式：依次比对 / 和值比对 / 概率和值。"""

    redundant_cleanup_enabled: bool = False
    """冗余清理（实验性）总开关；关闭时不产生任何记录与额外操作。"""

    redundant_cleanup_trigger: CleanupTriggerMode = CleanupTriggerMode.SCAN_COMPLETE
    """冗余清理的触发时机：仅在扫描到尾页时 / 所有情况下（含手动停止）。"""

    redundant_action: Action = Action.DEPRECATE
    """对判定为冗余的基质执行的操作（「基质操作规则」中「对于冗余基质」）。"""

    auto_page_flip: bool = True
    """扫描时是否自动翻页"""
    fix_grid_row_offset_after_page_flip: bool = True
    """是否启用翻页后网格行偏移修复（实验性质）"""
    fix_page_flip_overscroll: bool = False
    """是否启用翻页滚动过量修正（实验性质）。

    前端开关已移除，配置首次迁移到 v12 时强制关闭；字段保留供旧配置解析
    与调试脚本显式开启。
    """
    scan_click_delay_ms_windows: int = Field(default=300, ge=0, le=5000)
    """点击基质卡片后等待信息面板加载的时间（毫秒），默认 300。

    用于 Windows 原生客户端；网络不佳或性能受限时可调大，确保截图识别前
    界面已刷新；0 表示不额外等待。
    """
    scan_click_delay_ms_cloud: int = Field(default=300, ge=0, le=5000)
    """点击基质卡片后等待信息面板加载的时间（毫秒），默认 300。

    用于 Chromium 浏览器中的云·终末地窗口；值为 0 表示不额外等待。
    """
    skip_locked_essence: bool = False
    """是否在扫描前识别卡片的锁定角标，跳过已锁定的基质（不点击、不识别）。"""
    skip_deprecated_essence: bool = False
    """是否在扫描前识别卡片的弃用角标，跳过已弃用的基质（不点击、不识别）。"""

    sound_enabled: bool = True
    """提示音总开关；关闭后包括抢单成功在内的所有提示音都不播放。"""
    sound_volume: int = Field(default=100, ge=0, le=100)
    """提示音音量（0~100）。"""
    start_sound_enabled: bool = True
    """是否播放任务开始提示音。"""
    stop_sound_enabled: bool = True
    """是否播放手动停止提示音。"""
    complete_sound_enabled: bool = False
    """是否播放基质扫描自然完成提示音；默认关闭，避免升级后突然出声。"""
    start_sound: str = "enable"
    """开始提示音：内置音频 id 或自定义 WAV 文件绝对路径。"""
    stop_sound: str = "disable"
    """手动停止提示音：内置音频 id 或自定义 WAV 文件绝对路径。"""
    complete_sound: str = "audio1"
    """任务完成提示音：内置音频 id 或自定义 WAV 文件绝对路径。"""

    window_size_mode: WindowSizeMode = WindowSizeMode.REMEMBER
    """启动窗口大小的来源：默认 / 自定义 / 记住上次关闭时的大小。"""
    window_width: int = Field(
        default=DEFAULT_WINDOW_WIDTH, ge=WINDOW_WIDTH_MIN, le=WINDOW_WIDTH_MAX
    )
    """自定义模式下的窗口宽度（像素）。"""
    window_height: int = Field(
        default=DEFAULT_WINDOW_HEIGHT, ge=WINDOW_HEIGHT_MIN, le=WINDOW_HEIGHT_MAX
    )
    """自定义模式下的窗口高度（像素）。"""
    window_last_width: int = Field(
        default=DEFAULT_WINDOW_WIDTH, ge=WINDOW_WIDTH_MIN, le=WINDOW_WIDTH_MAX
    )
    """上次关闭时的窗口宽度（像素），由程序在退出时写入。"""
    window_last_height: int = Field(
        default=DEFAULT_WINDOW_HEIGHT, ge=WINDOW_HEIGHT_MIN, le=WINDOW_HEIGHT_MAX
    )
    """上次关闭时的窗口高度（像素），由程序在退出时写入。"""

    update_mirror: str = "github"
    """兼容旧字段：GitHub 下载镜像源。"""
    update_flow: str = DEFAULT_UPDATE_FLOW
    """更新流程：cn_yituliu, cn_mirrorchyan, github。"""
    update_github_mirror: str = "github"
    """GitHub 流程下载镜像源：github, ghproxy, fastgit 等。"""
    update_proxy: str = ""
    """更新代理地址，如 http://127.0.0.1:7890"""
    update_mirrorchyan_res_id: str = ""
    """Mirror 酱资源 ID，由 Mirror 酱后台分配。"""
    update_mirrorchyan_cdk: str = ""
    """Mirror 酱 CDK；日志中不得输出明文。"""
    update_mirrorchyan_user_agent: str = "EER_APP"
    """Mirror 酱来源统计标识。"""

    @model_validator(mode="before")
    @classmethod
    def _normalize_update_fields(cls, data: Any) -> Any:
        """在 v5 内兼容旧更新源字段，不提升配置版本。"""
        if not isinstance(data, dict):
            return data

        normalized = dict(data)
        legacy_mirror = str(normalized.get("update_mirror") or "")

        if "update_flow" not in normalized:
            if legacy_mirror in LEGACY_FLOW_ALIASES:
                normalized["update_flow"] = LEGACY_FLOW_ALIASES[legacy_mirror]
            else:
                normalized["update_flow"] = DEFAULT_UPDATE_FLOW
        else:
            normalized["update_flow"] = normalize_update_flow(
                str(normalized.get("update_flow") or "")
            )

        if "update_github_mirror" not in normalized:
            normalized["update_github_mirror"] = (
                legacy_mirror if legacy_mirror in MIRRORS else "github"
            )

        # 旧 cn 值自动替换为新流程字段；update_mirror 保持 GitHub 镜像语义。
        if normalized.get("update_mirror") in {YITULIU_FLOW, "cn"}:
            normalized["update_mirror"] = normalized["update_github_mirror"]

        if normalized.get("update_github_mirror") not in MIRRORS:
            normalized["update_github_mirror"] = "github"
        if normalized.get("update_mirror") not in MIRRORS:
            normalized["update_mirror"] = normalized["update_github_mirror"]

        return normalized

    @model_validator(mode="before")
    @classmethod
    def _normalize_window_fields(cls, data: Any) -> Any:
        """把非法的窗口字段归一化为默认值，避免一点小错让整份配置被重置。

        窗口尺寸是纯界面偏好：手工把 `window_size_mode` 拼错、或把宽高写成越界
        值，都会让 `UserSetting.model_validate` 整体失败；`UserSettingManager`
        随后按「非法配置」处理——备份文件并用默认值覆盖，用户其余设置一并丢失。
        这里就地纠正，让坏掉的窗口偏好只影响窗口本身。
        """
        if not isinstance(data, dict):
            return data

        normalized = dict(data)
        if normalized.get("window_size_mode") not in _WINDOW_SIZE_MODES:
            normalized["window_size_mode"] = WindowSizeMode.REMEMBER.value

        for prefix in ("", "last_"):
            width_key = f"window_{prefix}width"
            height_key = f"window_{prefix}height"
            width, height = clamp_window_size(
                normalized.get(width_key), normalized.get(height_key)
            )
            normalized[width_key] = width
            normalized[height_key] = height

        return normalized

    @staticmethod
    def _migrate_v2_to_v3(data: dict) -> None:
        """v2 → v3: 补充 v2 期间新增但未更新版本号的字段"""
        data.setdefault("non_five_star_behavior", "process")
        data.setdefault("auto_page_flip", True)

    @staticmethod
    def _migrate_v3_to_v4(data: dict) -> None:
        """v3 → v4: 添加更新镜像源和代理配置"""
        data.setdefault("update_mirror", "github")
        data.setdefault("update_proxy", "")

    @staticmethod
    def _migrate_v4_to_v5(data: dict) -> None:
        """v4 → v5: 添加 Mirror 酱配置字段。"""
        data.setdefault("update_mirrorchyan_res_id", "")
        data.setdefault("update_mirrorchyan_cdk", "")
        data.setdefault("update_mirrorchyan_user_agent", "EER_APP")
        legacy_mirror = data.get("update_mirror")
        if legacy_mirror == "cn":
            data["update_flow"] = YITULIU_FLOW
            data["update_mirror"] = "github"
            data.setdefault("update_github_mirror", "github")
        elif legacy_mirror in MIRRORS:
            data.setdefault("update_flow", DEFAULT_UPDATE_FLOW)
            data.setdefault("update_github_mirror", legacy_mirror)
        else:
            data.setdefault("update_flow", DEFAULT_UPDATE_FLOW)
            data.setdefault("update_github_mirror", "github")

    @staticmethod
    def _migrate_v5_to_v6(data: dict) -> None:
        """v5 → v6: 添加宝藏匹配方式、仅模式分类开关、同类型数量上限、分组模式和自定义名称。"""
        data.setdefault("treasure_essence_match_mode", "all")
        data.setdefault("high_level_treasure_match_mode", "any")
        data.setdefault("high_level_treasure_sum_threshold", 6)
        data.pop("high_level_treasure_stats", None)
        data.setdefault("high_level_treasure_only_check_attribute", True)
        data.setdefault("high_level_treasure_only_check_secondary", True)
        data.setdefault("high_level_treasure_only_check_skill", True)
        data.setdefault("same_type_treasure_limit_enabled", True)
        data.setdefault("same_type_treasure_limit", 1)
        data.setdefault("same_type_group_mode", "by_weapon")
        data.setdefault("same_type_keep_best", True)
        data.setdefault("fix_grid_row_offset_after_page_flip", True)
        data.setdefault("fix_page_flip_overscroll", False)
        for entry in data.get("treasure_essence_stats", []):
            entry.setdefault("name", "")
            entry.setdefault("no_prompt_switch", False)
        # 非无瑕基质专用的高等级判定设置
        data.setdefault("non_five_star_separate_high_level_settings", False)
        data.setdefault("non_five_star_high_level_attribute_threshold", 3)
        data.setdefault("non_five_star_high_level_secondary_threshold", 3)
        data.setdefault("non_five_star_high_level_skill_threshold", 3)
        data.setdefault("non_five_star_high_level_match_mode", "any")
        data.setdefault("non_five_star_high_level_sum_threshold", 6)
        data.setdefault("non_five_star_high_level_only_check_attribute", True)
        data.setdefault("non_five_star_high_level_only_check_secondary", True)
        data.setdefault("non_five_star_high_level_only_check_skill", True)

    @staticmethod
    def _migrate_v6_to_v7(data: dict) -> None:
        """v6 → v7: 添加留大弃小等级比较方式及非降级原则过滤开关。"""
        data.setdefault("same_type_keep_best_mode", "sum")
        data.setdefault("same_type_non_downgrade_filter", True)

    @staticmethod
    def _migrate_v7_to_v8(data: dict) -> None:
        """v7 → v8: 为自定义宝藏基质补齐稳定 ID。

        补齐顺序即列表顺序，与 profile 中旧格式 `custom_stat_{下标}` 的编号
        一一对应，启动时的 profile 迁移据此把引用改写为 `custom:{id}`。
        """
        seen: set[str] = set()
        for entry in data.get("treasure_essence_stats", []):
            if not isinstance(entry, dict):
                continue
            existing = entry.get("id")
            if not existing or existing in seen:
                entry["id"] = uuid4().hex
            seen.add(entry["id"])

    @staticmethod
    def _migrate_v8_to_v9(data: dict) -> None:
        """v8 → v9: 添加冗余清理（实验性）设置，默认关闭。"""
        data.setdefault("redundant_cleanup_enabled", False)
        data.setdefault("redundant_cleanup_trigger", "scan_complete")
        data.setdefault("redundant_action", "deprecate")

    @staticmethod
    def _migrate_v9_to_v10(data: dict) -> None:
        """v9 → v10: 添加"扫描前跳过已处理过的基质"开关（锁定 / 弃用各一个），
        默认关闭。"""
        data.setdefault("skip_locked_essence", False)
        data.setdefault("skip_deprecated_essence", False)

    @staticmethod
    def _migrate_v10_to_v11(data: dict) -> None:
        """v10 → v11: 添加窗口大小设置，默认沿用 1600×900 并记住上次关闭时的大小。"""
        data.setdefault("window_size_mode", "remember")
        data.setdefault("window_width", 1600)
        data.setdefault("window_height", 900)
        data.setdefault("window_last_width", 1600)
        data.setdefault("window_last_height", 900)

    @staticmethod
    def _migrate_v11_to_v12(data: dict) -> None:
        """v11 → v12: 添加「仅」模式的严格判定开关、「三项相加」的折算方式
        与提示音设置，并强制关闭已移除前端入口的翻页滚动过量修正开关。

        未发布前的同一次变更合并到同一个版本号：严格开关默认关闭（保持旧判定），
        相加方式默认按等级相加（保持旧行为），另两种折算的阈值给 +2/+2/+2 档默认值。
        提示音字段沿用原有开始/停止音效并默认开启；完成提示音是新增行为，默认关闭，
        避免老用户升级后第一次扫描完成时被突然出现的声音吓到。Windows 客户端与
        云·终末地浏览器的点击等待均沿用原固定值 300ms，保证旧行为不变。
        """
        data.setdefault("high_level_treasure_only_require_all_entries", False)
        data.setdefault("non_five_star_high_level_only_require_all_entries", False)
        data.setdefault("high_level_treasure_only_require_all_stat_types", False)
        data.setdefault("non_five_star_high_level_only_require_all_stat_types", False)
        data.setdefault("high_level_treasure_any_require_all_stat_types", False)
        data.setdefault("high_level_treasure_sum_require_all_stat_types", False)
        data.setdefault("non_five_star_high_level_any_require_all_stat_types", False)
        data.setdefault("non_five_star_high_level_sum_require_all_stat_types", False)
        data.setdefault("high_level_treasure_sum_mode", "level")
        data.setdefault("high_level_treasure_sum_weighted_threshold", 12)
        data.setdefault("high_level_treasure_sum_grease_threshold", 180)
        data.setdefault("non_five_star_high_level_sum_mode", "level")
        data.setdefault("non_five_star_high_level_sum_weighted_threshold", 12)
        data.setdefault("non_five_star_high_level_sum_grease_threshold", 180)
        data.setdefault("sound_enabled", True)
        data.setdefault("sound_volume", 100)
        data.setdefault("start_sound_enabled", True)
        data.setdefault("stop_sound_enabled", True)
        data.setdefault("complete_sound_enabled", False)
        data.setdefault("start_sound", "enable")
        data.setdefault("stop_sound", "disable")
        data.setdefault("complete_sound", "audio1")
        data.setdefault("scan_click_delay_ms_windows", 300)
        data.setdefault("scan_click_delay_ms_cloud", 300)
        # 该开关已无前端入口，旧配置即使保存过 True 也在首次迁移时关闭。
        data["fix_page_flip_overscroll"] = False

    # 迁移函数映射表：版本号 -> 迁移函数
    # 使用 __func__ 提取底层函数，避免存储 staticmethod 对象（兼容性更好）
    _MIGRATIONS: ClassVar[dict[int, Any]] = {
        2: _migrate_v2_to_v3.__func__,
        3: _migrate_v3_to_v4.__func__,
        4: _migrate_v4_to_v5.__func__,
        5: _migrate_v5_to_v6.__func__,
        6: _migrate_v6_to_v7.__func__,
        7: _migrate_v7_to_v8.__func__,
        8: _migrate_v8_to_v9.__func__,
        9: _migrate_v9_to_v10.__func__,
        10: _migrate_v10_to_v11.__func__,
        11: _migrate_v11_to_v12.__func__,
    }

    @classmethod
    def migrate_from_old_version(cls, old_data: dict) -> UserSetting:
        """从旧版本配置迁移到当前版本

        Args:
            old_data: 旧版本的配置字典

        Returns:
            迁移后的 UserSetting 实例

        Raises:
            ValueError: 如果版本号无效或缺少迁移路径
        """
        old_version = old_data.get("version", 1)

        # 验证版本号有效性
        if old_version < 1:
            raise ValueError(f"无效的配置版本: {old_version}")
        if old_version > cls._VERSION:
            raise ValueError("配置文件版本过高，请更新程序")

        # 链式迁移：逐版本升级
        while old_version < cls._VERSION:
            if old_version not in cls._MIGRATIONS:
                raise ValueError(f"缺少迁移路径: v{old_version} → v{old_version + 1}")
            cls._MIGRATIONS[old_version](old_data)
            old_version += 1

        # 更新版本号
        old_data["version"] = cls._VERSION

        # 验证并返回
        return cls.model_validate(old_data)

    def update_from_model(self, other: UserSetting) -> None:
        for field in self.__class__.model_fields:
            setattr(self, field, getattr(other, field))

    def update_from_dict(self, data: dict[str, Any]) -> None:
        model = UserSetting.model_validate(data)
        self.update_from_model(model)
