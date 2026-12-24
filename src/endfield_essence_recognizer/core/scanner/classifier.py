"""Layer 1：纯分类——判断基质是宝藏、养成材料还是跳过。

本模块是纯函数，不修改任何全局状态，不涉及认领/落盘逻辑。
"""

from endfield_essence_recognizer.core.recognition import RarityLabel
from endfield_essence_recognizer.core.scanner.evaluate import (
    _grease_sum,
    _weighted_sum,
)
from endfield_essence_recognizer.core.scanner.models import (
    ClassificationResult,
    EssenceData,
    EssenceQuality,
)
from endfield_essence_recognizer.game_data.models.v2 import StatType
from endfield_essence_recognizer.game_data.static_game_data import StaticGameData
from endfield_essence_recognizer.schemas.profile import CUSTOM_ID_PREFIX
from endfield_essence_recognizer.schemas.user_setting import (
    NonFiveStarBehavior,
    SumMode,
    TreasureMatchMode,
    UserSetting,
)

STAT_SLOTS = ("attribute", "secondary", "skill")


def _custom_stat_display(setting: UserSetting, key: str) -> str | None:
    """返回自定义基质的显示名称；非自定义 ID 返回 None。"""
    if not key.startswith(CUSTOM_ID_PREFIX):
        return None
    for treasure_stat in setting.treasure_essence_stats:
        if treasure_stat.id and f"{CUSTOM_ID_PREFIX}{treasure_stat.id}" == key:
            return treasure_stat.name or "未命名"
    return key


def _format_stat_key(
    stat_key: tuple[str | None, ...], static_game_data: StaticGameData | None
) -> str:
    """格式化属性组合为可读字符串。"""
    if not static_game_data:
        return str(stat_key)
    parts = []
    for stat_id in stat_key:
        name = _stat_display_name(static_game_data, stat_id)
        if stat_id is not None:
            parts.append(f"{name}({stat_id})")
        else:
            parts.append(name)
    return "、".join(parts)


# StatType → 对应 EssenceStats / 阈值配置中的字段名
_TYPE_TO_SLOT: dict[StatType, str] = {
    StatType.ATTRIBUTE: "attribute",
    StatType.SECONDARY: "secondary",
    StatType.SKILL: "skill",
}


def _has_all_stat_types(stat_types: list[StatType | None]) -> bool:
    """判断三个语义类型（基础 / 附加 / 技能）是否齐备。

    「和」判定要求三个语义类型都出现且达标，必须同时校验类型齐备 —— 只看
    "每个位置 >= 自身类型的阈值"时，重复类型会顶替缺失类型的位置。未使用
    预刻券时同类型多词条可能本身就是正常情况，但「和」仍要求三项齐全。
    """
    present_types = {stat_type for stat_type in stat_types if stat_type is not None}
    return present_types >= set(_TYPE_TO_SLOT)


def _get_threshold_for_type(
    stat_type: StatType | None,
    thresholds_by_type: dict[str, int],
) -> int | None:
    """根据 stat 的语义类型查找对应的判定阈值。"""
    if stat_type is None:
        return None
    slot = _TYPE_TO_SLOT.get(stat_type)
    if slot is None:
        return None
    return thresholds_by_type.get(slot)


def _matches_by_mode(
    matches: list[bool], configured_count: int, mode: TreasureMatchMode
) -> bool:
    if configured_count == 0:
        return False
    if mode == TreasureMatchMode.ANY:
        return any(matches)
    if mode == TreasureMatchMode.ALL:
        return configured_count == len(STAT_SLOTS) and all(matches)
    return all(matches)


def _matches_treasure_stats(
    treasure_stat,
    stats: list[str | None],
    stat_types: list[StatType | None],
    mode: TreasureMatchMode,
) -> bool:
    """检查基质是否匹配自定义宝藏基质条件。"""
    # 按类型构建查找表：type → 实际 stat_id
    type_to_actual: dict[StatType, str | None] = {}
    for stat_id, stat_type in zip(stats, stat_types, strict=True):
        if stat_type is not None and stat_type not in type_to_actual:
            type_to_actual[stat_type] = stat_id

    # 用户配置的期望值按类型查找
    configured_values = [
        treasure_stat.attribute,
        treasure_stat.secondary,
        treasure_stat.skill,
    ]
    expected_types = [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SKILL]

    matches = [
        expected == type_to_actual.get(expected_type)
        for expected, expected_type in zip(
            configured_values, expected_types, strict=True
        )
        if expected is not None
    ]
    return _matches_by_mode(matches, len(matches), mode)


def _stat_display_name(static_game_data: StaticGameData, stat_id: str | None) -> str:
    if stat_id is None:
        return "未知属性"
    stat = static_game_data.get_stat(stat_id)
    return stat.name if stat is not None else stat_id


def _format_high_level_info(
    static_game_data: StaticGameData,
    stats: list[str | None],
    levels: list[int | None],
    indexes: list[int],
) -> str:
    parts = [
        f"{_stat_display_name(static_game_data, stats[index])}+{levels[index]}"
        for index in indexes
        if stats[index] is not None and levels[index] is not None
    ]
    if not parts:
        return ""
    return f"（含高等级属性词条：{'、'.join(parts)}）"


def _resolve_sum_threshold(
    sum_mode: SumMode,
    level_threshold: int,
    weighted_threshold: int,
    grease_threshold: int,
) -> int:
    """按「三项相加」的折算方式取对应阈值。"""
    if sum_mode == SumMode.WEIGHTED:
        return weighted_threshold
    if sum_mode == SumMode.GREASE:
        return grease_threshold
    return level_threshold


def _sum_high_level_total(
    levels: list[int | None],
    stat_types: list[StatType | None],
    sum_mode: SumMode,
) -> float:
    """按折算方式计算三个词条的整体水平。

    只累加属性也识别出来的词条：属性未识别（stat_type 为 None）时，等级读数
    再高也无法确认是哪一档词条，与「仅」「和」「或」一致按不达标处理；概率
    和值 / 冷却脂消耗还依赖类型选档位表（技能上限 +3），类型不明会让未知行
    按 12 档表计分从而高估整体水平。

    等级相加只累加已识别的等级，缺失等级不贡献（保持旧的等级和口径）；概率
    和值 / 冷却脂消耗把属性已识别但等级缺失的词条按 1 级（权重 0）计入，与
    落盘时把 None 视作 1 级的口径一致。
    """
    recognized_levels = [
        None if stat_type is None else level
        for level, stat_type in zip(levels, stat_types, strict=True)
    ]
    if sum_mode == SumMode.LEVEL:
        return float(sum(level for level in recognized_levels if level is not None))
    normalized = tuple(1 if level is None else level for level in recognized_levels)
    if sum_mode == SumMode.GREASE:
        return _grease_sum(normalized, stat_types)
    return _weighted_sum(normalized, stat_types)


def _evaluate_high_level_treasure(
    data: EssenceData,
    setting: UserSetting,
    static_game_data: StaticGameData,
) -> tuple[bool, str]:
    """评估五无瑕基质的高等级属性词条。"""
    if not setting.high_level_treasure_enabled:
        return False, ""

    stats = data.stats
    stat_types = data.stat_types
    levels = data.levels
    mode = setting.high_level_treasure_match_mode
    only_require_all = setting.high_level_treasure_only_require_all_entries

    if mode == TreasureMatchMode.SUM:
        sum_mode = setting.high_level_treasure_sum_mode
        present_indexes = [
            i
            for i, (stat_id, stat_type, level) in enumerate(
                zip(stats, stat_types, levels, strict=True)
            )
            if stat_id is not None and stat_type is not None and level is not None
        ]
        if not present_indexes:
            return False, ""
        if (
            setting.high_level_treasure_sum_require_all_stat_types
            and not _has_all_stat_types(stat_types)
        ):
            return False, ""
        sum_threshold = _resolve_sum_threshold(
            sum_mode,
            setting.high_level_treasure_sum_threshold,
            setting.high_level_treasure_sum_weighted_threshold,
            setting.high_level_treasure_sum_grease_threshold,
        )
        # 阈值 0 时部分识别也会因缺失行计 0 而得到合计 0；只有三行都完整识别
        # 才能确认是「三项全 +1」的预期结果，不能把部分扫描当宝藏。
        if sum_threshold == 0 and len(present_indexes) < len(STAT_SLOTS):
            return False, ""
        total = _sum_high_level_total(levels, stat_types, sum_mode)
        if total < sum_threshold:
            return False, ""
        return True, _format_high_level_info(
            static_game_data, stats, levels, present_indexes
        )

    # 按类型构建阈值和 only_check 查找表
    thresholds_by_type: dict[str, int] = {
        "attribute": setting.high_level_treasure_attribute_threshold,
        "secondary": setting.high_level_treasure_secondary_threshold,
        "skill": setting.high_level_treasure_skill_threshold,
    }
    only_flags_by_type: dict[str, bool] = {
        "attribute": setting.high_level_treasure_only_check_attribute,
        "secondary": setting.high_level_treasure_only_check_secondary,
        "skill": setting.high_level_treasure_only_check_skill,
    }

    # 按每个位置的语义类型查找对应阈值进行判定
    original_slot_matches: list[bool] = []
    for stat_id, stat_type, level in zip(stats, stat_types, levels, strict=True):
        threshold = _get_threshold_for_type(stat_type, thresholds_by_type)
        if threshold is None or stat_id is None or level is None:
            original_slot_matches.append(False)
        else:
            original_slot_matches.append(level >= threshold)

    if mode == TreasureMatchMode.ONLY:
        # ONLY 模式：只检查勾选的类型，未勾选的类型不参与判定。勾选即要求存在：
        # 勾选的类型整行未识别到（类型为 None）时，该项直接记不达标。未使用预刻
        # 券时游戏本身就可能出现两个及以上的同类型词条，此时按 only_require_all
        # 决定是任一达标还是全部达标。
        per_type_entries: dict[str, list[bool]] = {}
        type_matched_indexes: dict[str, list[int]] = {}
        for i, (m, st) in enumerate(
            zip(original_slot_matches, stat_types, strict=True)
        ):
            if st is None:
                continue
            slot = _TYPE_TO_SLOT.get(st, "")
            if not only_flags_by_type.get(slot, False):
                continue
            per_type_entries.setdefault(slot, []).append(m)
            if m:
                type_matched_indexes.setdefault(slot, []).append(i)

        # 勾选但整行缺失的类型补空集合：下面按"非空且（任一/全部）达标"汇总，
        # 空集合即不达标，避免缺失类型从判定集合里消失（等于被放宽掉）
        for slot, checked in only_flags_by_type.items():
            if checked:
                per_type_entries.setdefault(slot, [])

        eval_matches = [
            bool(entries) and (all(entries) if only_require_all else any(entries))
            for entries in per_type_entries.values()
        ]
        matched_indexes = [
            idx
            for indexes in type_matched_indexes.values()
            if indexes  # 只包含至少有一个达标词条的类型
            for idx in indexes
        ]
    else:
        eval_matches = original_slot_matches
        if mode == TreasureMatchMode.ANY:
            matched_indexes = [i for i, m in enumerate(original_slot_matches) if m]
        else:
            matched_indexes = (
                list(range(len(STAT_SLOTS))) if all(original_slot_matches) else []
            )

    # 「和」还要求三个语义类型齐备：同类型重复（未使用预刻券时可能是正常
    # 情况）不能顶替缺失类型，否则类型不齐的基质也会被算作通过
    if mode == TreasureMatchMode.ALL and not _has_all_stat_types(stat_types):
        return False, ""
    if (
        mode == TreasureMatchMode.ANY
        and setting.high_level_treasure_any_require_all_stat_types
        and not _has_all_stat_types(stat_types)
    ):
        return False, ""
    if (
        mode == TreasureMatchMode.ONLY
        and setting.high_level_treasure_only_require_all_stat_types
        and not _has_all_stat_types(stat_types)
    ):
        return False, ""

    if not _matches_by_mode(eval_matches, len(eval_matches), mode):
        return False, ""

    return True, _format_high_level_info(
        static_game_data, stats, levels, matched_indexes
    )


def _evaluate_non_five_star_high_level(
    data: EssenceData,
    setting: UserSetting,
    static_game_data: StaticGameData,
) -> tuple[bool, str]:
    """评估非无瑕基质的高等级属性词条。

    如果启用了独立设置，使用非无暇基质专用的高等级判定设置；
    否则使用宝藏基质判定规则中的高等级设置。
    """
    # 判断是否使用独立设置
    if setting.non_five_star_separate_high_level_settings:
        thresholds_by_type: dict[str, int] = {
            "attribute": setting.non_five_star_high_level_attribute_threshold,
            "secondary": setting.non_five_star_high_level_secondary_threshold,
            "skill": setting.non_five_star_high_level_skill_threshold,
        }
        mode = setting.non_five_star_high_level_match_mode
        sum_mode = setting.non_five_star_high_level_sum_mode
        sum_level_threshold = setting.non_five_star_high_level_sum_threshold
        sum_weighted_threshold = setting.non_five_star_high_level_sum_weighted_threshold
        sum_grease_threshold = setting.non_five_star_high_level_sum_grease_threshold
        only_require_all = setting.non_five_star_high_level_only_require_all_entries
        only_require_all_types = (
            setting.non_five_star_high_level_only_require_all_stat_types
        )
        any_require_all = setting.non_five_star_high_level_any_require_all_stat_types
        sum_require_all = setting.non_five_star_high_level_sum_require_all_stat_types
        only_flags_by_type: dict[str, bool] = {
            "attribute": setting.non_five_star_high_level_only_check_attribute,
            "secondary": setting.non_five_star_high_level_only_check_secondary,
            "skill": setting.non_five_star_high_level_only_check_skill,
        }
    else:
        # 使用宝藏基质判定规则中的高等级设置
        if not setting.high_level_treasure_enabled:
            return False, ""
        thresholds_by_type = {
            "attribute": setting.high_level_treasure_attribute_threshold,
            "secondary": setting.high_level_treasure_secondary_threshold,
            "skill": setting.high_level_treasure_skill_threshold,
        }
        mode = setting.high_level_treasure_match_mode
        sum_mode = setting.high_level_treasure_sum_mode
        sum_level_threshold = setting.high_level_treasure_sum_threshold
        sum_weighted_threshold = setting.high_level_treasure_sum_weighted_threshold
        sum_grease_threshold = setting.high_level_treasure_sum_grease_threshold
        only_require_all = setting.high_level_treasure_only_require_all_entries
        only_require_all_types = setting.high_level_treasure_only_require_all_stat_types
        any_require_all = setting.high_level_treasure_any_require_all_stat_types
        sum_require_all = setting.high_level_treasure_sum_require_all_stat_types
        only_flags_by_type = {
            "attribute": setting.high_level_treasure_only_check_attribute,
            "secondary": setting.high_level_treasure_only_check_secondary,
            "skill": setting.high_level_treasure_only_check_skill,
        }

    stats = data.stats
    stat_types = data.stat_types
    levels = data.levels

    if mode == TreasureMatchMode.SUM:
        present_indexes = [
            i
            for i, (stat_id, stat_type, level) in enumerate(
                zip(stats, stat_types, levels, strict=True)
            )
            if stat_id is not None and stat_type is not None and level is not None
        ]
        if not present_indexes:
            return False, ""
        if sum_require_all and not _has_all_stat_types(stat_types):
            return False, ""
        sum_threshold = _resolve_sum_threshold(
            sum_mode,
            sum_level_threshold,
            sum_weighted_threshold,
            sum_grease_threshold,
        )
        # 与无瑕路径一致：阈值 0 只接受三行都完整识别出的「三项全 +1」结果。
        if sum_threshold == 0 and len(present_indexes) < len(STAT_SLOTS):
            return False, ""
        total = _sum_high_level_total(levels, stat_types, sum_mode)
        if total < sum_threshold:
            return False, ""
        return True, _format_high_level_info(
            static_game_data, stats, levels, present_indexes
        )

    # 按每个位置的语义类型查找对应阈值进行判定
    original_slot_matches: list[bool] = []
    for stat_id, stat_type, level in zip(stats, stat_types, levels, strict=True):
        threshold = _get_threshold_for_type(stat_type, thresholds_by_type)
        if threshold is None or stat_id is None or level is None:
            original_slot_matches.append(False)
        else:
            original_slot_matches.append(level >= threshold)

    if mode == TreasureMatchMode.ONLY:
        # ONLY 模式：只检查勾选的类型，未勾选的类型不参与判定。勾选即要求存在：
        # 勾选的类型整行未识别到（类型为 None）时，该项直接记不达标。未使用预刻
        # 券时游戏本身就可能出现两个及以上的同类型词条，此时按 only_require_all
        # 决定是任一达标还是全部达标。
        per_type_entries: dict[str, list[bool]] = {}
        type_matched_indexes: dict[str, list[int]] = {}
        for i, (m, st) in enumerate(
            zip(original_slot_matches, stat_types, strict=True)
        ):
            if st is None:
                continue
            slot = _TYPE_TO_SLOT.get(st, "")
            if not only_flags_by_type.get(slot, False):
                continue
            per_type_entries.setdefault(slot, []).append(m)
            if m:
                type_matched_indexes.setdefault(slot, []).append(i)

        # 勾选但整行缺失的类型补空集合：下面按"非空且（任一/全部）达标"汇总，
        # 空集合即不达标，避免缺失类型从判定集合里消失（等于被放宽掉）
        for slot, checked in only_flags_by_type.items():
            if checked:
                per_type_entries.setdefault(slot, [])

        eval_matches = [
            bool(entries) and (all(entries) if only_require_all else any(entries))
            for entries in per_type_entries.values()
        ]
        matched_indexes = [
            idx
            for indexes in type_matched_indexes.values()
            if indexes  # 只包含至少有一个达标词条的类型
            for idx in indexes
        ]
    else:
        eval_matches = original_slot_matches
        if mode == TreasureMatchMode.ANY:
            matched_indexes = [i for i, m in enumerate(original_slot_matches) if m]
        else:
            matched_indexes = (
                list(range(len(STAT_SLOTS))) if all(original_slot_matches) else []
            )

    # 「和」还要求三个语义类型齐备：同类型重复（未使用预刻券时可能是正常
    # 情况）不能顶替缺失类型，否则类型不齐的基质也会被算作通过
    if mode == TreasureMatchMode.ALL and not _has_all_stat_types(stat_types):
        return False, ""
    if (
        mode == TreasureMatchMode.ANY
        and any_require_all
        and not _has_all_stat_types(stat_types)
    ):
        return False, ""
    if (
        mode == TreasureMatchMode.ONLY
        and only_require_all_types
        and not _has_all_stat_types(stat_types)
    ):
        return False, ""

    if not _matches_by_mode(eval_matches, len(eval_matches), mode):
        return False, ""

    return True, _format_high_level_info(
        static_game_data, stats, levels, matched_indexes
    )


def classify_essence(
    data: EssenceData,
    setting: UserSetting,
    static_game_data: StaticGameData,
) -> ClassificationResult:
    """Layer 1：纯分类——判断基质是宝藏、养成材料还是跳过。

    不涉及认领、落盘或任何全局状态修改。

    Args:
        data: 原始识别数据（属性、等级、稀有度）。
        setting: 用户设置（阈值、自定义规则、拦截列表）。
        static_game_data: 静态游戏数据（武器、属性表）。

    Returns:
        ClassificationResult，包含分类结果和匹配的武器 ID。
    """
    # ── 非无瑕基质处理 ──
    if data.rarity != RarityLabel.FIVE:
        if setting.non_five_star_behavior == NonFiveStarBehavior.SKIP:
            return ClassificationResult(
                quality=EssenceQuality.SKIP,
            )
        if setting.non_five_star_behavior == NonFiveStarBehavior.STOP:
            return ClassificationResult(
                quality=EssenceQuality.SKIP,
                stop_scan=True,
            )
        if setting.non_five_star_behavior == NonFiveStarBehavior.HIGH_LEVEL_ONLY:
            is_high_level, high_level_info = _evaluate_non_five_star_high_level(
                data, setting, static_game_data
            )
            if is_high_level:
                return ClassificationResult(
                    quality=EssenceQuality.TREASURE,
                    is_high_level=True,
                    high_level_info=high_level_info,
                )
            return ClassificationResult(
                quality=EssenceQuality.TRASH,
                is_high_level=False,
            )

    # ── 高等级属性词条检测 ──
    is_high_level_treasure, high_level_info = _evaluate_high_level_treasure(
        data, setting, static_game_data
    )

    # ── 武器匹配 ──
    # 按语义类型构建武器匹配三元组（每种类型取第一个出现的 stat）
    type_to_stat: dict[StatType, str | None] = {}
    for stat_id, stat_type in zip(data.stats, data.stat_types, strict=True):
        if (
            stat_type is not None
            and stat_id is not None
            and stat_type not in type_to_stat
        ):
            type_to_stat[stat_type] = stat_id
    weapon_attr = type_to_stat.get(StatType.ATTRIBUTE)
    weapon_sec = type_to_stat.get(StatType.SECONDARY)
    weapon_skill = type_to_stat.get(StatType.SKILL)

    matched_weapon_ids = set(
        static_game_data.find_weapons_by_stats(weapon_attr, weapon_sec, weapon_skill)
    )

    # ── 自定义宝藏基质匹配 ──
    custom_treasure_name: str | None = None
    for treasure_stat in setting.treasure_essence_stats:
        if _matches_treasure_stats(
            treasure_stat,
            data.stats,
            data.stat_types,
            setting.treasure_essence_match_mode,
        ):
            candidate_ids = set(matched_weapon_ids)
            if treasure_stat.id:
                candidate_ids.add(f"{CUSTOM_ID_PREFIX}{treasure_stat.id}")
            non_trash_ids = candidate_ids - set(setting.trash_weapon_ids)
            custom_treasure_name = treasure_stat.name
            if non_trash_ids:
                return ClassificationResult(
                    quality=EssenceQuality.TREASURE,
                    matched_weapon_ids=non_trash_ids,
                    all_matched_weapon_ids=candidate_ids,
                    all_blocked=False,
                    is_high_level=is_high_level_treasure,
                    high_level_info=high_level_info,
                    custom_treasure_name=custom_treasure_name,
                )
            # 无 id 的自定义基质且未匹配内置武器
            return ClassificationResult(
                quality=EssenceQuality.TREASURE,
                matched_weapon_ids=set(),
                all_matched_weapon_ids=candidate_ids,
                all_blocked=True,
                is_high_level=is_high_level_treasure,
                high_level_info=high_level_info,
                custom_treasure_name=custom_treasure_name,
            )

    # ── 无匹配武器 ──
    if not matched_weapon_ids:
        if is_high_level_treasure:
            return ClassificationResult(
                quality=EssenceQuality.TREASURE,
                is_high_level=True,
                high_level_info=high_level_info,
            )
        return ClassificationResult(
            quality=EssenceQuality.TRASH,
        )

    # ── 有匹配武器：检查拦截列表 ──
    non_trash_weapon_ids = matched_weapon_ids - set(setting.trash_weapon_ids)

    if non_trash_weapon_ids:
        return ClassificationResult(
            quality=EssenceQuality.TREASURE,
            matched_weapon_ids=non_trash_weapon_ids,
            all_matched_weapon_ids=matched_weapon_ids,
            all_blocked=False,
            is_high_level=is_high_level_treasure,
            high_level_info=high_level_info,
        )

    # 所有匹配武器均被拦截
    if is_high_level_treasure:
        return ClassificationResult(
            quality=EssenceQuality.TREASURE,
            matched_weapon_ids=matched_weapon_ids,
            all_matched_weapon_ids=matched_weapon_ids,
            all_blocked=True,
            is_high_level=True,
            high_level_info=high_level_info,
        )

    return ClassificationResult(
        quality=EssenceQuality.TRASH,
        matched_weapon_ids=matched_weapon_ids,
        all_matched_weapon_ids=matched_weapon_ids,
        all_blocked=True,
        is_high_level=False,
    )
