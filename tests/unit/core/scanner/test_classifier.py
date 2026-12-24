"""Tests for Layer 1: classifier.py — pure classification logic."""

from unittest.mock import MagicMock

import pytest

from endfield_essence_recognizer.core.recognition import (
    AbandonStatusLabel,
    LockStatusLabel,
    RarityLabel,
)
from endfield_essence_recognizer.core.scanner.classifier import classify_essence
from endfield_essence_recognizer.core.scanner.models import (
    EssenceData,
    EssenceQuality,
)
from endfield_essence_recognizer.game_data.models.v2 import EssenceStatV2, StatType
from endfield_essence_recognizer.schemas.user_setting import (
    EssenceStats,
    NonFiveStarBehavior,
    SumMode,
    TreasureMatchMode,
    UserSetting,
)


def _make_stat(stat_id: str, stat_type: StatType) -> EssenceStatV2:
    return EssenceStatV2(stat_id=stat_id, name=stat_id, type=stat_type)


_STAT_A = _make_stat("A", StatType.ATTRIBUTE)
_STAT_B = _make_stat("B", StatType.SECONDARY)
_STAT_C = _make_stat("C", StatType.SKILL)

_MOCK_STAT_TABLE: dict[str, EssenceStatV2] = {
    "A": _STAT_A,
    "B": _STAT_B,
    "C": _STAT_C,
}


@pytest.fixture
def mock_static_game_data():
    mock_data = MagicMock()
    mock_data.get_stat.side_effect = lambda sid: _MOCK_STAT_TABLE.get(sid)
    mock_data.find_weapons_by_stats.return_value = []
    mock_data.get_weapon.return_value = None
    mock_data.get_weapon_type.return_value = None
    return mock_data


@pytest.fixture
def default_settings():
    return UserSetting()


@pytest.fixture
def default_essence_data():
    return EssenceData(
        stats=["A", "B", "C"],
        stat_types=[StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SKILL],
        levels=[0, 0, 0],
        rarity=RarityLabel.OTHER,
        abandon_label=AbandonStatusLabel.NOT_ABANDONED,
        lock_label=LockStatusLabel.NOT_LOCKED,
    )


def test_classify_trash_no_match(
    mock_static_game_data, default_settings, default_essence_data
):
    """无匹配武器且无自定义规则 → TRASH。"""
    result = classify_essence(
        default_essence_data, default_settings, mock_static_game_data
    )
    assert result.quality == EssenceQuality.TRASH
    assert result.matched_weapon_ids == set()
    assert result.is_high_level is False


def test_classify_treasure_custom_match(
    mock_static_game_data, default_settings, default_essence_data
):
    """匹配自定义宝藏基质 → TREASURE。"""
    default_settings.treasure_essence_stats = [
        EssenceStats(attribute="A", secondary="B", skill="C")
    ]
    result = classify_essence(
        default_essence_data, default_settings, mock_static_game_data
    )
    assert result.quality == EssenceQuality.TREASURE
    assert result.custom_treasure_name is not None  # 有自定义基质名称


def test_classify_treasure_weapon_match(
    mock_static_game_data, default_settings, default_essence_data
):
    """匹配武器 → TREASURE。"""
    mock_static_game_data.find_weapons_by_stats.return_value = ["wpn_001"]
    result = classify_essence(
        default_essence_data, default_settings, mock_static_game_data
    )
    assert result.quality == EssenceQuality.TREASURE
    assert "wpn_001" in result.matched_weapon_ids


def test_classify_treasure_all_blocked(
    mock_static_game_data, default_settings, default_essence_data
):
    """所有匹配武器被拦截 + 高等级 → TREASURE（all_blocked=True）。"""
    default_settings.treasure_essence_stats = [
        EssenceStats(attribute="A", secondary="B", skill="C")
    ]
    default_settings.high_level_treasure_enabled = True
    default_settings.high_level_treasure_attribute_threshold = 1
    default_settings.high_level_treasure_secondary_threshold = 1
    default_settings.high_level_treasure_skill_threshold = 1
    essence = EssenceData(
        stats=["A", "B", "C"],
        stat_types=[StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SKILL],
        levels=[6, 6, 3],
        rarity=RarityLabel.FIVE,
        abandon_label=AbandonStatusLabel.NOT_ABANDONED,
        lock_label=LockStatusLabel.NOT_LOCKED,
    )
    result = classify_essence(essence, default_settings, mock_static_game_data)
    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True


def test_classify_skip_non_five_star(
    mock_static_game_data, default_settings, default_essence_data
):
    """非无瑕基质 + SKIP 行为 → SKIP。"""
    default_settings.non_five_star_behavior = NonFiveStarBehavior.SKIP
    essence = EssenceData(
        stats=["A", "B", "C"],
        stat_types=[StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SKILL],
        levels=[0, 0, 0],
        rarity=RarityLabel.OTHER,
        abandon_label=AbandonStatusLabel.NOT_ABANDONED,
        lock_label=LockStatusLabel.NOT_LOCKED,
    )
    result = classify_essence(essence, default_settings, mock_static_game_data)
    assert result.quality == EssenceQuality.SKIP


def test_classify_skip_stop(mock_static_game_data, default_settings):
    """非无瑕基质 + STOP 行为 → SKIP + stop_scan=True。"""
    default_settings.non_five_star_behavior = NonFiveStarBehavior.STOP
    essence = EssenceData(
        stats=["A", "B", "C"],
        stat_types=[StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SKILL],
        levels=[0, 0, 0],
        rarity=RarityLabel.OTHER,
        abandon_label=AbandonStatusLabel.NOT_ABANDONED,
        lock_label=LockStatusLabel.NOT_LOCKED,
    )
    result = classify_essence(essence, default_settings, mock_static_game_data)
    assert result.quality == EssenceQuality.SKIP
    assert result.stop_scan is True


def test_classify_high_level_treasure(mock_static_game_data, default_settings):
    """五无瑕基质 + 高等级属性 → TREASURE + is_high_level=True。"""
    default_settings.high_level_treasure_enabled = True
    default_settings.high_level_treasure_attribute_threshold = 5
    essence = EssenceData(
        stats=["A", "B", "C"],
        stat_types=[StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SKILL],
        levels=[6, 6, 3],
        rarity=RarityLabel.FIVE,
        abandon_label=AbandonStatusLabel.NOT_ABANDONED,
        lock_label=LockStatusLabel.NOT_LOCKED,
    )
    result = classify_essence(essence, default_settings, mock_static_game_data)
    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True
    assert "高等级" in result.high_level_info


def _make_essence(
    stats: list[str | None],
    stat_types: list[StatType | None],
    levels: list[int | None],
    rarity: RarityLabel = RarityLabel.FIVE,
) -> EssenceData:
    return EssenceData(
        stats=stats,
        stat_types=stat_types,
        levels=levels,
        rarity=rarity,
        abandon_label=AbandonStatusLabel.NOT_ABANDONED,
        lock_label=LockStatusLabel.NOT_LOCKED,
    )


def _enable_all_mode(setting: UserSetting) -> UserSetting:
    """启用「和」模式并把三项阈值都设为最低的 +1。"""
    setting.high_level_treasure_enabled = True
    setting.high_level_treasure_match_mode = TreasureMatchMode.ALL
    setting.high_level_treasure_attribute_threshold = 1
    setting.high_level_treasure_secondary_threshold = 1
    setting.high_level_treasure_skill_threshold = 1
    return setting


def _enable_only_mode(
    setting: UserSetting,
    check_attribute: bool = True,
    check_secondary: bool = True,
    check_skill: bool = True,
    threshold: int = 1,
    require_all_entries: bool = False,
) -> UserSetting:
    """启用「仅」模式、勾选指定类型，并设置阈值与严格口径开关。"""
    setting.high_level_treasure_enabled = True
    setting.high_level_treasure_match_mode = TreasureMatchMode.ONLY
    setting.high_level_treasure_attribute_threshold = threshold
    setting.high_level_treasure_secondary_threshold = threshold
    setting.high_level_treasure_skill_threshold = min(threshold, 3)
    setting.high_level_treasure_only_require_all_entries = require_all_entries
    setting.high_level_treasure_only_check_attribute = check_attribute
    setting.high_level_treasure_only_check_secondary = check_secondary
    setting.high_level_treasure_only_check_skill = check_skill
    return setting


def test_all_mode_treasure_when_three_types_present(
    mock_static_game_data, default_settings
):
    """「和」模式：三个类型齐备且全部达标 → TREASURE。"""
    setting = _enable_all_mode(default_settings)
    essence = _make_essence(
        ["A", "B", "C"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SKILL],
        [1, 1, 1],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True


def test_all_mode_requires_three_stat_types(mock_static_game_data, default_settings):
    """「和」模式：同类型重复导致类型不齐时不能判为宝藏。

    未使用预刻券时同类型多词条可能是正常情况，但「和」仍要求三个语义类型
    齐备；只校验"每个位置 ≥ 阈值"会把这种基质误判为宝藏。
    """
    setting = _enable_all_mode(default_settings)
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [1, 1, 1],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


def test_all_mode_requires_types_in_any_order(mock_static_game_data, default_settings):
    """「和」模式：类型齐备时与词条显示顺序无关，仍判宝藏。"""
    setting = _enable_all_mode(default_settings)
    essence = _make_essence(
        ["C", "A", "B"],
        [StatType.SKILL, StatType.ATTRIBUTE, StatType.SECONDARY],
        [1, 1, 1],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True


def test_non_five_star_all_mode_requires_three_stat_types(
    mock_static_game_data, default_settings
):
    """非无瑕基质独立设置下的「和」模式同样要求三个类型齐备。"""
    setting = default_settings
    setting.non_five_star_behavior = NonFiveStarBehavior.HIGH_LEVEL_ONLY
    setting.non_five_star_separate_high_level_settings = True
    setting.non_five_star_high_level_match_mode = TreasureMatchMode.ALL
    setting.non_five_star_high_level_attribute_threshold = 1
    setting.non_five_star_high_level_secondary_threshold = 1
    setting.non_five_star_high_level_skill_threshold = 1
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [1, 1, 1],
        rarity=RarityLabel.FOUR,
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


def test_only_mode_missing_checked_type_fails(mock_static_game_data, default_settings):
    """「仅」模式勾选即要求存在：技能整行缺失时该项不达标，不能靠其余两项通过。"""
    setting = _enable_only_mode(default_settings)
    essence = _make_essence(
        ["A", "B", None],
        [StatType.ATTRIBUTE, StatType.SECONDARY, None],
        [1, 1, None],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


def test_only_mode_subset_selection_requires_each_checked_type(
    mock_static_game_data, default_settings
):
    """只勾选附加+技能、阈值 2：附加+2 达标但技能缺失 → 养成材料。"""
    setting = _enable_only_mode(default_settings, False, True, True, threshold=2)
    essence = _make_essence(
        ["A", "B", None],
        [StatType.ATTRIBUTE, StatType.SECONDARY, None],
        [6, 2, None],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


def test_only_mode_high_purity_single_checked_type_treasure(
    mock_static_game_data, default_settings
):
    """高纯基质只识别到一条附加词条：只勾选存在的附加（+3）→ 宝藏。

    「勾选即要求存在」不要求凑够三类，勾选的那一项存在且达标即可。
    """
    setting = _enable_only_mode(default_settings, False, True, False, threshold=3)
    essence = _make_essence(
        ["B", None, None],
        [StatType.SECONDARY, None, None],
        [3, None, None],
        rarity=RarityLabel.FOUR,
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True


def test_only_mode_high_purity_checked_type_absent_fails(
    mock_static_game_data, default_settings
):
    """高纯基质只有附加：同时勾选技能时技能不存在 → 养成材料。"""
    setting = _enable_only_mode(default_settings, False, True, True, threshold=2)
    essence = _make_essence(
        ["B", None, None],
        [StatType.SECONDARY, None, None],
        [3, None, None],
        rarity=RarityLabel.FOUR,
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH


def test_only_mode_duplicate_type_lenient_uses_any_entry(
    mock_static_game_data, default_settings
):
    """只勾选附加时，同类型多个词条按默认宽松口径：任一个达标即通过。"""
    setting = _enable_only_mode(default_settings, False, True, False, threshold=3)
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [3, 2, 4],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True


def test_only_mode_without_any_checked_type_present_fails(
    mock_static_game_data, default_settings
):
    """「仅」模式只勾选技能时，技能缺失 → 判定集合为空，不成立。"""
    setting = _enable_only_mode(default_settings, False, False, True)
    essence = _make_essence(
        ["A", "B", None],
        [StatType.ATTRIBUTE, StatType.SECONDARY, None],
        [1, 1, None],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH


def test_only_mode_with_all_checks_disabled_fails(
    mock_static_game_data, default_settings
):
    """「仅」模式三个类型全不勾选时没有判定项，不能因为空集合而通过。"""
    setting = _enable_only_mode(default_settings, False, False, False)
    essence = _make_essence(
        ["A", "B", "C"],
        _FULL_TYPES,
        [6, 6, 3],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


def test_only_mode_ignores_unchecked_types(mock_static_game_data, default_settings):
    """「仅」模式只勾选基础时，未勾选的附加/技能缺失不影响判定。"""
    setting = _enable_only_mode(default_settings, True, False, False)
    essence = _make_essence(
        ["A", None, None], [StatType.ATTRIBUTE, None, None], [1, None, None]
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True


def test_non_five_star_only_mode_missing_checked_type_fails(
    mock_static_game_data, default_settings
):
    """非无瑕基质独立设置下的「仅」模式同样遵循"勾选即要求存在"。"""
    setting = default_settings
    setting.non_five_star_behavior = NonFiveStarBehavior.HIGH_LEVEL_ONLY
    setting.non_five_star_separate_high_level_settings = True
    setting.non_five_star_high_level_match_mode = TreasureMatchMode.ONLY
    setting.non_five_star_high_level_attribute_threshold = 1
    setting.non_five_star_high_level_secondary_threshold = 1
    setting.non_five_star_high_level_skill_threshold = 1
    setting.non_five_star_high_level_only_check_attribute = True
    setting.non_five_star_high_level_only_check_secondary = True
    setting.non_five_star_high_level_only_check_skill = True
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [1, 2, 3],
        rarity=RarityLabel.FOUR,
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


def test_only_mode_lenient_allows_single_entry_above_threshold(
    mock_static_game_data, default_settings
):
    """「仅」默认（严格开关关闭）：同类型只要一个词条达标即通过。

    未使用预刻券时会出现 A/B/B 这类同类型多词条：附加+2 未达阈值 3、
    附加+4 达标，宽松口径下附加类型记为通过（只勾选附加，基础未勾选）。
    """
    setting = _enable_only_mode(default_settings, False, True, False, threshold=3)
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [3, 2, 4],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True


def test_only_mode_strict_requires_every_entry_of_same_type(
    mock_static_game_data, default_settings
):
    """严格开关开启：同类型的每个词条都要达标，附加+2 未达标 → 养成材料。"""
    setting = _enable_only_mode(
        default_settings, False, True, False, threshold=3, require_all_entries=True
    )
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [3, 2, 4],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


def test_only_mode_strict_passes_when_every_entry_meets_threshold(
    mock_static_game_data, default_settings
):
    """严格开关开启且同类型词条都达标 → 宝藏。"""
    setting = _enable_only_mode(
        default_settings, False, True, False, threshold=3, require_all_entries=True
    )
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [3, 3, 4],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True


def test_only_mode_strict_missing_checked_type_fails(
    mock_static_game_data, default_settings
):
    """严格开关下勾选的类型缺失同样不成立（存在性要求与严格口径互不替代）。"""
    setting = _enable_only_mode(
        default_settings, False, True, True, threshold=3, require_all_entries=True
    )
    essence = _make_essence(
        ["A", "B", None],
        [StatType.ATTRIBUTE, StatType.SECONDARY, None],
        [3, 4, None],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


def test_require_all_entries_flag_does_not_affect_any_mode(
    mock_static_game_data, default_settings
):
    """严格开关只作用于「仅」模式，「或」模式不受影响。"""
    setting = default_settings
    setting.high_level_treasure_enabled = True
    setting.high_level_treasure_match_mode = TreasureMatchMode.ANY
    setting.high_level_treasure_attribute_threshold = 3
    setting.high_level_treasure_secondary_threshold = 3
    setting.high_level_treasure_skill_threshold = 3
    setting.high_level_treasure_only_require_all_entries = True
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [3, 2, 4],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True


def test_non_five_star_only_mode_strict_requires_every_entry(
    mock_static_game_data, default_settings
):
    """非无瑕基质独立设置下的严格开关同样生效。"""
    setting = default_settings
    setting.non_five_star_behavior = NonFiveStarBehavior.HIGH_LEVEL_ONLY
    setting.non_five_star_separate_high_level_settings = True
    setting.non_five_star_high_level_match_mode = TreasureMatchMode.ONLY
    setting.non_five_star_high_level_attribute_threshold = 3
    setting.non_five_star_high_level_secondary_threshold = 3
    setting.non_five_star_high_level_skill_threshold = 3
    setting.non_five_star_high_level_only_require_all_entries = True
    setting.non_five_star_high_level_only_check_attribute = False
    setting.non_five_star_high_level_only_check_secondary = True
    setting.non_five_star_high_level_only_check_skill = False
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [3, 2, 4],
        rarity=RarityLabel.FOUR,
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


def test_non_five_star_only_mode_inherits_strict_flag_without_separate_settings(
    mock_static_game_data, default_settings
):
    """未开启区分设置时，非无瑕基质沿用无瑕的严格开关。"""
    setting = default_settings
    setting.non_five_star_behavior = NonFiveStarBehavior.HIGH_LEVEL_ONLY
    setting.non_five_star_separate_high_level_settings = False
    _enable_only_mode(
        setting,
        False,
        True,
        False,
        threshold=3,
        require_all_entries=True,
    )
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [3, 2, 4],
        rarity=RarityLabel.FOUR,
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


def _enable_sum_mode(setting: UserSetting, sum_mode: SumMode) -> UserSetting:
    """启用「三项相加」并指定折算方式（阈值沿用默认值）。"""
    setting.high_level_treasure_enabled = True
    setting.high_level_treasure_match_mode = TreasureMatchMode.SUM
    setting.high_level_treasure_sum_mode = sum_mode
    return setting


_FULL_TYPES = [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SKILL]


def test_sum_mode_level_adds_raw_levels(mock_static_game_data, default_settings):
    """默认按等级相加：+2/+2/+2 = 6 达到默认阈值，+2/+2/+1 = 5 不达标。"""
    setting = _enable_sum_mode(default_settings, SumMode.LEVEL)

    passed = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [2, 2, 2]),
        setting,
        mock_static_game_data,
    )
    failed = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [2, 2, 1]),
        setting,
        mock_static_game_data,
    )

    assert passed.quality == EssenceQuality.TREASURE
    assert passed.is_high_level is True
    assert failed.quality == EssenceQuality.TRASH


def test_sum_mode_grease_uses_coolant_total(mock_static_game_data, default_settings):
    """冷却脂消耗：默认阈值 180 ≈ +2/+2/+2（30+30+120）；+2/+2/+1 只有 60。"""
    setting = _enable_sum_mode(default_settings, SumMode.GREASE)

    passed = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [2, 2, 2]),
        setting,
        mock_static_game_data,
    )
    failed = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [2, 2, 1]),
        setting,
        mock_static_game_data,
    )

    assert passed.quality == EssenceQuality.TREASURE
    assert failed.quality == EssenceQuality.TRASH


def test_sum_mode_weighted_uses_probability_sum(
    mock_static_game_data, default_settings
):
    """概率和值：默认阈值 12 ≈ +2/+2/+2（1.67+1.67+9.17）；+2/+2/+1 只有 3.33。"""
    setting = _enable_sum_mode(default_settings, SumMode.WEIGHTED)

    passed = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [2, 2, 2]),
        setting,
        mock_static_game_data,
    )
    failed = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [2, 2, 1]),
        setting,
        mock_static_game_data,
    )

    assert passed.quality == EssenceQuality.TREASURE
    assert failed.quality == EssenceQuality.TRASH


def test_sum_mode_grease_counts_skill_slot_differently(
    mock_static_game_data, default_settings
):
    """技能词条上限 +3：+3 = 420 冷却脂，+2 = 120。"""
    setting = _enable_sum_mode(default_settings, SumMode.GREASE)
    setting.high_level_treasure_sum_grease_threshold = 420

    passed = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [1, 1, 3]),
        setting,
        mock_static_game_data,
    )
    failed = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [1, 1, 2]),
        setting,
        mock_static_game_data,
    )

    assert passed.quality == EssenceQuality.TREASURE
    assert failed.quality == EssenceQuality.TRASH


def test_sum_mode_thresholds_are_independent_per_mode(
    mock_static_game_data, default_settings
):
    """每种折算方式用自己的阈值，切换方式不会误用别的阈值。"""
    setting = _enable_sum_mode(default_settings, SumMode.GREASE)
    setting.high_level_treasure_sum_threshold = 15
    setting.high_level_treasure_sum_grease_threshold = 181
    essence = _make_essence(["A", "B", "C"], _FULL_TYPES, [2, 2, 2])

    failed = classify_essence(essence, setting, mock_static_game_data)

    setting.high_level_treasure_sum_grease_threshold = 180
    passed = classify_essence(essence, setting, mock_static_game_data)

    assert failed.quality == EssenceQuality.TRASH
    assert passed.quality == EssenceQuality.TREASURE


def test_sum_mode_treats_missing_level_as_level_one(
    mock_static_game_data, default_settings
):
    """概率和值/冷却脂模式把缺失等级按 1 级（权重 0）计入。"""
    setting = _enable_sum_mode(default_settings, SumMode.GREASE)
    setting.high_level_treasure_sum_grease_threshold = 200

    passed = classify_essence(
        _make_essence(
            ["A", None, None],
            [StatType.ATTRIBUTE, None, None],
            [4, None, None],
        ),
        setting,
        mock_static_game_data,
    )
    failed = classify_essence(
        _make_essence(
            ["A", None, None],
            [StatType.ATTRIBUTE, None, None],
            [3, None, None],
        ),
        setting,
        mock_static_game_data,
    )

    assert passed.quality == EssenceQuality.TREASURE
    assert failed.quality == EssenceQuality.TRASH


def test_sum_mode_level_does_not_count_missing_level(
    mock_static_game_data, default_settings
):
    """等级相加保持旧口径：缺失等级不贡献，不能按 1 级多加 1 分。"""
    setting = _enable_sum_mode(default_settings, SumMode.LEVEL)
    setting.high_level_treasure_sum_threshold = 13
    essence = _make_essence(
        ["A", "B", "C"],
        _FULL_TYPES,
        [6, 6, None],
    )

    failed = classify_essence(essence, setting, mock_static_game_data)
    setting.high_level_treasure_sum_threshold = 12
    passed = classify_essence(essence, setting, mock_static_game_data)

    assert failed.quality == EssenceQuality.TRASH
    assert passed.quality == EssenceQuality.TREASURE


def test_sum_mode_ignores_rows_without_recognized_stat(
    mock_static_game_data, default_settings
):
    """属性未识别的行不计入整体水平：等级读数再高也不参与（与仅/和/或 一致）。"""
    setting = _enable_sum_mode(default_settings, SumMode.LEVEL)
    # 第三行等级 6 但属性未识别，若被计入会到 10；只算已识别的两行是 4 < 6
    essence = _make_essence(
        ["A", "B", None],
        [StatType.ATTRIBUTE, StatType.SECONDARY, None],
        [2, 2, 6],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


def test_sum_mode_weighted_ignores_rows_without_recognized_stat(
    mock_static_game_data, default_settings
):
    """概率和值折算：类型不明的行不能按 12 档表计分（否则 6 级 = 72.04 会高估）。"""
    setting = _enable_sum_mode(default_settings, SumMode.WEIGHTED)
    # +2/+2 已识别 = 3.33；第三行等级 6 若按 12 档表计分会到 75.38 直接过阈值 12
    essence = _make_essence(
        ["A", "B", None],
        [StatType.ATTRIBUTE, StatType.SECONDARY, None],
        [2, 2, 6],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH


def test_sum_mode_grease_ignores_rows_without_recognized_stat(
    mock_static_game_data, default_settings
):
    """冷却脂消耗折算：类型不明的行不能按 12 档表计分（否则 6 级 = 910 会高估）。"""
    setting = _enable_sum_mode(default_settings, SumMode.GREASE)
    # +2/+2 已识别 = 60；第三行等级 6 若按 12 档表计分会到 970 直接过阈值 180
    essence = _make_essence(
        ["A", "B", None],
        [StatType.ATTRIBUTE, StatType.SECONDARY, None],
        [2, 2, 6],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH


def test_sum_mode_info_skips_stat_without_recognized_type(
    mock_static_game_data, default_settings
):
    """属性未识别的行不计入合计，也不能出现在命中明细里。"""
    setting = _enable_sum_mode(default_settings, SumMode.LEVEL)
    setting.high_level_treasure_sum_threshold = 6
    setting.high_level_treasure_attribute_threshold = 3
    setting.high_level_treasure_secondary_threshold = 3
    setting.high_level_treasure_skill_threshold = 3

    result = classify_essence(
        _make_essence(
            ["A", "B", "unknown"],
            [StatType.ATTRIBUTE, StatType.SECONDARY, None],
            [6, 2, 6],
        ),
        setting,
        mock_static_game_data,
    )

    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True
    assert "unknown+6" not in result.high_level_info
    assert "A+6" in result.high_level_info


def test_non_five_star_sum_mode_info_skips_stat_without_recognized_type(
    mock_static_game_data, default_settings
):
    """非无瑕独立设置的三项相加同样不把类型未知的行写进命中明细。"""
    setting = default_settings
    setting.non_five_star_behavior = NonFiveStarBehavior.HIGH_LEVEL_ONLY
    setting.non_five_star_separate_high_level_settings = True
    setting.non_five_star_high_level_match_mode = TreasureMatchMode.SUM
    setting.non_five_star_high_level_sum_mode = SumMode.LEVEL
    setting.non_five_star_high_level_sum_threshold = 6

    result = classify_essence(
        _make_essence(
            ["A", "B", "unknown"],
            [StatType.ATTRIBUTE, StatType.SECONDARY, None],
            [6, 2, 6],
            rarity=RarityLabel.FOUR,
        ),
        setting,
        mock_static_game_data,
    )

    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True
    assert "unknown+6" not in result.high_level_info
    assert "A+6" in result.high_level_info


@pytest.mark.parametrize("sum_mode", [SumMode.WEIGHTED, SumMode.GREASE])
def test_sum_mode_zero_threshold_rejects_unrecognized_essence(
    mock_static_game_data, default_settings, sum_mode
):
    """阈值 0 不能把完全无法识别的基质判成宝藏（否则会触发错误锁定）。"""
    setting = _enable_sum_mode(default_settings, sum_mode)
    if sum_mode == SumMode.WEIGHTED:
        setting.high_level_treasure_sum_weighted_threshold = 0
    else:
        setting.high_level_treasure_sum_grease_threshold = 0

    result = classify_essence(
        _make_essence(
            [None, None, None],
            [None, None, None],
            [None, None, None],
        ),
        setting,
        mock_static_game_data,
    )

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


@pytest.mark.parametrize("sum_mode", [SumMode.WEIGHTED, SumMode.GREASE])
def test_sum_mode_zero_threshold_rejects_missing_levels(
    mock_static_game_data, default_settings, sum_mode
):
    """类型已识别但三个等级全缺失时，同样不能用阈值 0 蒙混通过。"""
    setting = _enable_sum_mode(default_settings, sum_mode)
    if sum_mode == SumMode.WEIGHTED:
        setting.high_level_treasure_sum_weighted_threshold = 0
    else:
        setting.high_level_treasure_sum_grease_threshold = 0

    result = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [None, None, None]),
        setting,
        mock_static_game_data,
    )

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


@pytest.mark.parametrize("sum_mode", [SumMode.WEIGHTED, SumMode.GREASE])
def test_sum_mode_zero_threshold_rejects_partial_recognition(
    mock_static_game_data, default_settings, sum_mode
):
    """阈值 0 只接受三行都识别出的全 +1，部分识别不能当宝藏。"""
    setting = _enable_sum_mode(default_settings, sum_mode)
    if sum_mode == SumMode.WEIGHTED:
        setting.high_level_treasure_sum_weighted_threshold = 0
    else:
        setting.high_level_treasure_sum_grease_threshold = 0

    result = classify_essence(
        _make_essence(
            ["A", None, None],
            [StatType.ATTRIBUTE, None, None],
            [1, None, None],
        ),
        setting,
        mock_static_game_data,
    )

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


@pytest.mark.parametrize("sum_mode", [SumMode.WEIGHTED, SumMode.GREASE])
def test_sum_mode_zero_threshold_accepts_all_level_one(
    mock_static_game_data, default_settings, sum_mode
):
    """三项全为 +1（0 分）时仍应按阈值 0 判为宝藏。"""
    setting = _enable_sum_mode(default_settings, sum_mode)
    if sum_mode == SumMode.WEIGHTED:
        setting.high_level_treasure_sum_weighted_threshold = 0
    else:
        setting.high_level_treasure_sum_grease_threshold = 0

    result = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [1, 1, 1]),
        setting,
        mock_static_game_data,
    )

    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True
    assert result.high_level_info


@pytest.mark.parametrize("sum_mode", [SumMode.LEVEL, SumMode.WEIGHTED, SumMode.GREASE])
def test_sum_mode_duplicate_types_can_reach_max_threshold(
    mock_static_game_data, default_settings, sum_mode
):
    """同类型多词条允许出现：三个非技能 +6 才能触达真正的上限。"""
    setting = _enable_sum_mode(default_settings, sum_mode)
    setting.high_level_treasure_sum_threshold = 18
    setting.high_level_treasure_sum_weighted_threshold = 216
    setting.high_level_treasure_sum_grease_threshold = 2730

    result = classify_essence(
        _make_essence(
            ["A", "B", "C"],
            [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
            [6, 6, 6],
        ),
        setting,
        mock_static_game_data,
    )

    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True


@pytest.mark.parametrize("sum_mode", [SumMode.WEIGHTED, SumMode.GREASE])
def test_non_five_star_sum_mode_zero_threshold_rejects_unrecognized(
    mock_static_game_data, default_settings, sum_mode
):
    """非无瑕独立设置下的阈值 0 同样不能接受完全未识别的基质。"""
    setting = default_settings
    setting.non_five_star_behavior = NonFiveStarBehavior.HIGH_LEVEL_ONLY
    setting.non_five_star_separate_high_level_settings = True
    setting.non_five_star_high_level_match_mode = TreasureMatchMode.SUM
    setting.non_five_star_high_level_sum_mode = sum_mode
    if sum_mode == SumMode.WEIGHTED:
        setting.non_five_star_high_level_sum_weighted_threshold = 0
    else:
        setting.non_five_star_high_level_sum_grease_threshold = 0

    result = classify_essence(
        _make_essence(
            [None, None, None],
            [None, None, None],
            [None, None, None],
            rarity=RarityLabel.FOUR,
        ),
        setting,
        mock_static_game_data,
    )

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


@pytest.mark.parametrize("sum_mode", [SumMode.WEIGHTED, SumMode.GREASE])
def test_non_five_star_sum_mode_zero_threshold_rejects_partial_recognition(
    mock_static_game_data, default_settings, sum_mode
):
    """非无瑕路径的阈值 0 同样拒绝部分识别。"""
    setting = default_settings
    setting.non_five_star_behavior = NonFiveStarBehavior.HIGH_LEVEL_ONLY
    setting.non_five_star_separate_high_level_settings = True
    setting.non_five_star_high_level_match_mode = TreasureMatchMode.SUM
    setting.non_five_star_high_level_sum_mode = sum_mode
    if sum_mode == SumMode.WEIGHTED:
        setting.non_five_star_high_level_sum_weighted_threshold = 0
    else:
        setting.non_five_star_high_level_sum_grease_threshold = 0

    result = classify_essence(
        _make_essence(
            ["A", None, None],
            [StatType.ATTRIBUTE, None, None],
            [1, None, None],
            rarity=RarityLabel.FOUR,
        ),
        setting,
        mock_static_game_data,
    )

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


def test_non_five_star_sum_mode_uses_own_settings(
    mock_static_game_data, default_settings
):
    """非无瑕基质独立设置下的相加方式与阈值同样生效。"""
    setting = default_settings
    setting.non_five_star_behavior = NonFiveStarBehavior.HIGH_LEVEL_ONLY
    setting.non_five_star_separate_high_level_settings = True
    setting.non_five_star_high_level_match_mode = TreasureMatchMode.SUM
    setting.non_five_star_high_level_sum_mode = SumMode.GREASE
    setting.non_five_star_high_level_sum_threshold = 7
    setting.non_five_star_high_level_sum_weighted_threshold = 13
    setting.non_five_star_high_level_sum_grease_threshold = 180
    # +2/+2/+2：等级和 6（阈值 7 不过）、概率和值 12.5（阈值 13 不过）、
    # 冷却脂 180（阈值 180 通过），只有选中 GREASE 折算才能判为宝藏。
    essence = _make_essence(
        ["A", "B", "C"], _FULL_TYPES, [2, 2, 2], rarity=RarityLabel.FOUR
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True


def test_non_five_star_weighted_sum_mode_reports_info(
    mock_static_game_data, default_settings
):
    """非无瑕独立设置下概率和值模式也能通过并生成命中明细。"""
    setting = default_settings
    setting.non_five_star_behavior = NonFiveStarBehavior.HIGH_LEVEL_ONLY
    setting.non_five_star_separate_high_level_settings = True
    setting.non_five_star_high_level_match_mode = TreasureMatchMode.SUM
    setting.non_five_star_high_level_sum_mode = SumMode.WEIGHTED
    setting.non_five_star_high_level_sum_threshold = 7
    setting.non_five_star_high_level_sum_weighted_threshold = 12
    setting.non_five_star_high_level_sum_grease_threshold = 181
    # +2/+2/+2：等级和 6（阈值 7 不过）、概率和值 12.5（阈值 12 通过）、
    # 冷却脂 180（阈值 181 不过），只有选中 WEIGHTED 折算才能判为宝藏。
    essence = _make_essence(
        ["A", "B", "C"], _FULL_TYPES, [2, 2, 2], rarity=RarityLabel.FOUR
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True
    assert "A+2" in result.high_level_info


def test_non_five_star_sum_mode_inherits_without_separate_settings(
    mock_static_game_data, default_settings
):
    """未开启区分设置时，非无瑕基质沿用无瑕的相加方式与阈值。"""
    setting = _enable_sum_mode(default_settings, SumMode.GREASE)
    setting.high_level_treasure_sum_threshold = 7
    setting.high_level_treasure_sum_weighted_threshold = 13
    setting.high_level_treasure_sum_grease_threshold = 180
    setting.non_five_star_behavior = NonFiveStarBehavior.HIGH_LEVEL_ONLY
    setting.non_five_star_separate_high_level_settings = False
    essence = _make_essence(
        ["A", "B", "C"], _FULL_TYPES, [2, 2, 2], rarity=RarityLabel.FOUR
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TREASURE
    assert result.is_high_level is True


@pytest.mark.parametrize(
    ("require_all_stat_types", "expected_quality"),
    [
        (False, EssenceQuality.TREASURE),
        (True, EssenceQuality.TRASH),
    ],
)
def test_any_mode_require_all_stat_types_toggle(
    mock_static_game_data,
    default_settings,
    require_all_stat_types,
    expected_quality,
):
    """「或」模式：开关关闭时不要求类型齐全，开启后同类型重复不能顶替缺失类型。"""
    setting = default_settings
    setting.high_level_treasure_enabled = True
    setting.high_level_treasure_match_mode = TreasureMatchMode.ANY
    setting.high_level_treasure_attribute_threshold = 3
    setting.high_level_treasure_secondary_threshold = 3
    setting.high_level_treasure_skill_threshold = 3
    setting.high_level_treasure_any_require_all_stat_types = require_all_stat_types
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [2, 4, 2],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == expected_quality
    assert result.is_high_level is (expected_quality == EssenceQuality.TREASURE)


def test_any_mode_require_all_stat_types_still_needs_one_threshold(
    mock_static_game_data, default_settings
):
    """「或」模式开启类型齐全后，仍要求至少一项达到阈值。"""
    setting = default_settings
    setting.high_level_treasure_enabled = True
    setting.high_level_treasure_match_mode = TreasureMatchMode.ANY
    setting.high_level_treasure_attribute_threshold = 3
    setting.high_level_treasure_secondary_threshold = 3
    setting.high_level_treasure_skill_threshold = 3
    setting.high_level_treasure_any_require_all_stat_types = True
    passed = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [2, 4, 2]),
        setting,
        mock_static_game_data,
    )
    failed = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [2, 2, 2]),
        setting,
        mock_static_game_data,
    )

    assert passed.quality == EssenceQuality.TREASURE
    assert passed.is_high_level is True
    assert failed.quality == EssenceQuality.TRASH
    assert failed.is_high_level is False


@pytest.mark.parametrize("sum_mode", [SumMode.LEVEL, SumMode.WEIGHTED, SumMode.GREASE])
def test_sum_mode_require_all_stat_types_rejects_duplicate_types(
    mock_static_game_data, default_settings, sum_mode
):
    """「三项相加」开启类型齐全后，同类型三项即使达到上限也不通过。"""
    setting = _enable_sum_mode(default_settings, sum_mode)
    setting.high_level_treasure_sum_threshold = 18
    setting.high_level_treasure_sum_weighted_threshold = 216
    setting.high_level_treasure_sum_grease_threshold = 2730
    setting.high_level_treasure_sum_require_all_stat_types = True

    result = classify_essence(
        _make_essence(
            ["A", "B", "B"],
            [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
            [6, 6, 6],
        ),
        setting,
        mock_static_game_data,
    )

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


def test_sum_mode_require_all_stat_types_still_checks_threshold(
    mock_static_game_data, default_settings
):
    """「三项相加」开启类型齐全后，仍按合计是否达到阈值判定。"""
    setting = _enable_sum_mode(default_settings, SumMode.LEVEL)
    setting.high_level_treasure_sum_require_all_stat_types = True
    passed = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [2, 2, 2]),
        setting,
        mock_static_game_data,
    )
    failed = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [2, 2, 1]),
        setting,
        mock_static_game_data,
    )

    assert passed.quality == EssenceQuality.TREASURE
    assert passed.is_high_level is True
    assert failed.quality == EssenceQuality.TRASH
    assert failed.is_high_level is False


@pytest.mark.parametrize(
    ("require_all_stat_types", "expected_quality"),
    [
        (False, EssenceQuality.TREASURE),
        (True, EssenceQuality.TRASH),
    ],
)
def test_non_five_star_any_mode_require_all_stat_types_toggle(
    mock_static_game_data,
    default_settings,
    require_all_stat_types,
    expected_quality,
):
    """非无瑕独立设置的「或」模式使用自己的类型齐全开关。"""
    setting = default_settings
    setting.non_five_star_behavior = NonFiveStarBehavior.HIGH_LEVEL_ONLY
    setting.non_five_star_separate_high_level_settings = True
    setting.non_five_star_high_level_match_mode = TreasureMatchMode.ANY
    setting.non_five_star_high_level_attribute_threshold = 3
    setting.non_five_star_high_level_secondary_threshold = 3
    setting.non_five_star_high_level_skill_threshold = 3
    setting.non_five_star_high_level_any_require_all_stat_types = require_all_stat_types
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [2, 4, 2],
        rarity=RarityLabel.FOUR,
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == expected_quality
    assert result.is_high_level is (expected_quality == EssenceQuality.TREASURE)


@pytest.mark.parametrize(
    ("require_all_stat_types", "expected_quality"),
    [
        (False, EssenceQuality.TREASURE),
        (True, EssenceQuality.TRASH),
    ],
)
def test_non_five_star_sum_mode_require_all_stat_types_toggle(
    mock_static_game_data,
    default_settings,
    require_all_stat_types,
    expected_quality,
):
    """非无瑕独立设置的「三项相加」使用自己的类型齐全开关。"""
    setting = default_settings
    setting.non_five_star_behavior = NonFiveStarBehavior.HIGH_LEVEL_ONLY
    setting.non_five_star_separate_high_level_settings = True
    setting.non_five_star_high_level_match_mode = TreasureMatchMode.SUM
    setting.non_five_star_high_level_sum_mode = SumMode.LEVEL
    setting.non_five_star_high_level_sum_threshold = 18
    setting.non_five_star_high_level_sum_require_all_stat_types = require_all_stat_types
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [6, 6, 6],
        rarity=RarityLabel.FOUR,
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == expected_quality
    assert result.is_high_level is (expected_quality == EssenceQuality.TREASURE)


@pytest.mark.parametrize(
    ("match_mode", "global_flag", "non_five_star_flag"),
    [
        (
            TreasureMatchMode.ANY,
            "high_level_treasure_any_require_all_stat_types",
            "non_five_star_high_level_any_require_all_stat_types",
        ),
        (
            TreasureMatchMode.SUM,
            "high_level_treasure_sum_require_all_stat_types",
            "non_five_star_high_level_sum_require_all_stat_types",
        ),
    ],
)
def test_non_five_star_inherits_type_requirement_without_separate_settings(
    mock_static_game_data,
    default_settings,
    match_mode,
    global_flag,
    non_five_star_flag,
):
    """未开启区分设置时，非无瑕基质沿用全局的类型齐全开关。"""
    setting = default_settings
    setting.non_five_star_behavior = NonFiveStarBehavior.HIGH_LEVEL_ONLY
    setting.non_five_star_separate_high_level_settings = False
    _enable_sum_mode(setting, SumMode.LEVEL)
    setting.high_level_treasure_match_mode = match_mode
    setting.high_level_treasure_sum_threshold = 18
    setattr(setting, global_flag, True)
    setattr(setting, non_five_star_flag, False)
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [6, 6, 6],
        rarity=RarityLabel.FOUR,
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False


@pytest.mark.parametrize(
    ("require_all_stat_types", "expected_quality"),
    [
        (False, EssenceQuality.TREASURE),
        (True, EssenceQuality.TRASH),
    ],
)
def test_only_mode_require_all_stat_types_toggle(
    mock_static_game_data,
    default_settings,
    require_all_stat_types,
    expected_quality,
):
    """「仅」模式：开启类型齐全后，同类型重复不能顶替未勾选的类型。"""
    setting = _enable_only_mode(
        default_settings,
        check_attribute=False,
        check_secondary=True,
        check_skill=False,
        threshold=3,
    )
    setting.high_level_treasure_only_require_all_stat_types = require_all_stat_types
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [2, 4, 2],
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == expected_quality
    assert result.is_high_level is (expected_quality == EssenceQuality.TREASURE)


def test_only_mode_require_all_stat_types_still_needs_checked_type(
    mock_static_game_data, default_settings
):
    """「仅」模式开启类型齐全后，勾选类型仍必须存在且达标。"""
    setting = _enable_only_mode(
        default_settings,
        check_attribute=False,
        check_secondary=True,
        check_skill=False,
        threshold=3,
    )
    setting.high_level_treasure_only_require_all_stat_types = True
    passed = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [2, 4, 2]),
        setting,
        mock_static_game_data,
    )
    failed = classify_essence(
        _make_essence(["A", "B", "C"], _FULL_TYPES, [2, 2, 2]),
        setting,
        mock_static_game_data,
    )

    assert passed.quality == EssenceQuality.TREASURE
    assert passed.is_high_level is True
    assert failed.quality == EssenceQuality.TRASH
    assert failed.is_high_level is False


@pytest.mark.parametrize(
    ("require_all_stat_types", "expected_quality"),
    [
        (False, EssenceQuality.TREASURE),
        (True, EssenceQuality.TRASH),
    ],
)
def test_non_five_star_only_mode_require_all_stat_types_toggle(
    mock_static_game_data,
    default_settings,
    require_all_stat_types,
    expected_quality,
):
    """非无瑕独立设置的「仅」模式使用自己的类型齐全开关。"""
    setting = default_settings
    setting.non_five_star_behavior = NonFiveStarBehavior.HIGH_LEVEL_ONLY
    setting.non_five_star_separate_high_level_settings = True
    setting.non_five_star_high_level_match_mode = TreasureMatchMode.ONLY
    setting.non_five_star_high_level_only_check_attribute = False
    setting.non_five_star_high_level_only_check_secondary = True
    setting.non_five_star_high_level_only_check_skill = False
    setting.non_five_star_high_level_secondary_threshold = 3
    setting.non_five_star_high_level_only_require_all_stat_types = (
        require_all_stat_types
    )
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [2, 4, 2],
        rarity=RarityLabel.FOUR,
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == expected_quality
    assert result.is_high_level is (expected_quality == EssenceQuality.TREASURE)


def test_non_five_star_only_mode_inherits_type_requirement_without_separate_settings(
    mock_static_game_data, default_settings
):
    """未开启区分设置时，非无瑕「仅」模式沿用全局的类型齐全开关。"""
    setting = default_settings
    setting.non_five_star_behavior = NonFiveStarBehavior.HIGH_LEVEL_ONLY
    setting.non_five_star_separate_high_level_settings = False
    _enable_only_mode(
        setting,
        check_attribute=False,
        check_secondary=True,
        check_skill=False,
        threshold=3,
    )
    setting.high_level_treasure_only_require_all_stat_types = True
    setting.non_five_star_high_level_only_require_all_stat_types = False
    essence = _make_essence(
        ["A", "B", "B"],
        [StatType.ATTRIBUTE, StatType.SECONDARY, StatType.SECONDARY],
        [2, 4, 2],
        rarity=RarityLabel.FOUR,
    )

    result = classify_essence(essence, setting, mock_static_game_data)

    assert result.quality == EssenceQuality.TRASH
    assert result.is_high_level is False
