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
    """「和」模式：同一类型重复出现（技能词条缺失）不能判为宝藏。

    无瑕基质固定有基础/附加/技能三个词条，缺词条表现为某个类型空缺、另一个
    类型被重复识别；只校验"每个位置 ≥ 阈值"会把这种基质误判为宝藏。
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
    """高纯基质只有两条词条：只勾选存在的附加（+3）→ 宝藏。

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
