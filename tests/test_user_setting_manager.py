import json
import os

import pytest
from pydantic import ValidationError

from endfield_essence_recognizer.exceptions import ConfigVersionMismatchError
from endfield_essence_recognizer.schemas.user_setting import UserSetting
from endfield_essence_recognizer.services.user_setting_manager import (
    UserSettingManager,
)


@pytest.fixture
def settings_file(tmp_path):
    return tmp_path / "settings.json"


@pytest.fixture
def manager(settings_file):
    return UserSettingManager(settings_file)


def test_manager_initial_state(manager, settings_file):
    """测试 UserSettingManager 的初始状态。"""
    assert manager._user_setting_file == settings_file
    assert isinstance(manager.get_user_setting(), UserSetting)


def test_get_user_setting_returns_copy(manager):
    """测试 get_user_setting 返回配置的深拷贝。"""
    s1 = manager.get_user_setting()
    s2 = manager.get_user_setting()
    assert s1 == s2
    assert s1 is not s2


def test_load_user_setting_file_not_exists(manager, settings_file):
    """测试从不存在的文件加载时创建默认配置文件。"""
    assert not settings_file.exists()
    manager.load_user_setting()
    assert settings_file.exists()
    # 应该是默认配置
    assert manager.get_user_setting().trash_weapon_ids == []


def test_load_user_setting_valid_file(manager, settings_file):
    """测试有效的配置文件能正确加载到内存。"""
    data = {
        "version": UserSetting._VERSION,
        "trash_weapon_ids": ["weapon_1"],
        "treasure_essence_stats": [
            {
                "name": "自定义基质",
                "attribute": "atk",
                "secondary": "crit",
                "skill": None,
            }
        ],
    }
    settings_file.write_text(json.dumps(data), encoding="utf-8")

    manager.load_user_setting()
    setting = manager.get_user_setting()
    assert setting.trash_weapon_ids == ["weapon_1"]
    assert len(setting.treasure_essence_stats) == 1
    assert setting.treasure_essence_stats[0].attribute == "atk"
    assert setting.treasure_essence_stats[0].name == "自定义基质"


def test_load_user_setting_invalid_version_backups_file(manager, settings_file):
    """测试无效版本的文件被备份并替换为默认配置。"""
    data = {
        "version": -1,  # 错误版本
        "trash_weapon_ids": ["old_weapon"],
    }
    settings_file.write_text(json.dumps(data), encoding="utf-8")

    manager.load_user_setting()

    # 检查备份文件存在（带时间戳）
    backup_files = list(settings_file.parent.glob("settings.backup.*.json"))
    assert len(backup_files) == 1
    backup_file = backup_files[0]
    assert json.loads(backup_file.read_text(encoding="utf-8"))["trash_weapon_ids"] == [
        "old_weapon"
    ]

    # 当前配置应该是默认值
    assert manager.get_user_setting().trash_weapon_ids == []
    # 新文件应该已保存默认配置
    assert settings_file.exists()
    assert (
        json.loads(settings_file.read_text(encoding="utf-8"))["version"]
        == UserSetting._VERSION
    )


def test_load_user_setting_corrupt_json_backups_file(manager, settings_file):
    """测试损坏的 JSON 文件被备份并替换为默认配置。"""
    settings_file.write_text("not a json", encoding="utf-8")

    manager.load_user_setting()

    # 检查备份文件存在（带时间戳）
    backup_files = list(settings_file.parent.glob("settings.backup.*.json"))
    assert len(backup_files) == 1
    backup_file = backup_files[0]
    assert backup_file.read_text(encoding="utf-8") == "not a json"

    assert manager.get_user_setting().version == UserSetting._VERSION


def test_update_from_dict_version_mismatch(manager):
    """测试 update_from_dict 在版本不匹配时抛出 ConfigVersionMismatchError。"""
    data = {"version": -1, "trash_weapon_ids": ["test"]}
    with pytest.raises(ConfigVersionMismatchError) as excinfo:
        manager.update_from_dict(data)
    assert excinfo.value.expected == UserSetting._VERSION
    assert excinfo.value.got == -1


def test_update_from_user_setting_version_mismatch(manager):
    """测试 update_from_user_setting 在版本不匹配时抛出 ConfigVersionMismatchError。"""
    other = UserSetting()
    other.version = -1
    with pytest.raises(ConfigVersionMismatchError) as excinfo:
        manager.update_from_user_setting(other)
    assert excinfo.value.expected == UserSetting._VERSION
    assert excinfo.value.got == -1


def test_save_user_setting(manager, settings_file):
    """测试 save_user_setting 能正确将内存中的配置持久化到磁盘。"""
    # 访问私有成员用于测试设置
    setting = manager._user_setting
    setting.trash_weapon_ids = ["test_save"]
    manager.save_user_setting()

    assert settings_file.exists()
    data = json.loads(settings_file.read_text(encoding="utf-8"))
    assert data["trash_weapon_ids"] == ["test_save"]


def test_save_user_setting_keeps_previous_file_on_write_failure(
    manager, settings_file, monkeypatch
):
    """写盘失败时保留原有配置，且不留下临时文件。

    配置写盘走临时文件 + `os.replace`：直接截断重写一旦中途失败，配置文件就只剩
    半截 JSON，下次启动会把整份配置判为非法并重置。
    """
    manager._user_setting.trash_weapon_ids = ["before_failure"]
    manager.save_user_setting()
    before = settings_file.read_text(encoding="utf-8")

    def _fail_replace(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(
        "endfield_essence_recognizer.services.user_setting_manager.os.replace",
        _fail_replace,
    )
    manager._user_setting.trash_weapon_ids = ["after_failure"]
    manager.save_user_setting()

    assert settings_file.read_text(encoding="utf-8") == before
    assert list(settings_file.parent.glob(f".{settings_file.name}.*.tmp")) == []


def test_update_sound_enabled_persists(manager, settings_file):
    """只更新总开关并写盘，不影响其他配置。"""
    assert manager.update_sound_enabled(False) is True
    data = json.loads(settings_file.read_text(encoding="utf-8"))
    assert data["sound_enabled"] is False
    assert manager.get_user_setting().sound_enabled is False


def test_update_sound_enabled_rolls_back_on_write_failure(manager, monkeypatch):
    """写盘失败时返回 False，并回滚内存中的开关值。"""
    monkeypatch.setattr(
        "endfield_essence_recognizer.services.user_setting_manager."
        "_save_user_setting_to_file",
        lambda _model, _path: False,
    )
    assert manager.update_sound_enabled(False) is False
    assert manager.get_user_setting().sound_enabled is True


def test_update_from_dict(manager, settings_file):
    """测试 update_from_dict 更新配置并保存到磁盘。"""
    manager.update_from_dict({"trash_weapon_ids": ["dict_update"]})
    assert manager.get_user_setting().trash_weapon_ids == ["dict_update"]
    assert json.loads(settings_file.read_text(encoding="utf-8"))[
        "trash_weapon_ids"
    ] == ["dict_update"]


def test_update_from_user_setting(manager, settings_file):
    """测试 update_from_user_setting 更新配置并保存到磁盘。"""
    new_setting = UserSetting(trash_weapon_ids=["model_update"])
    manager.update_from_user_setting(new_setting)
    assert manager.get_user_setting().trash_weapon_ids == ["model_update"]
    assert json.loads(settings_file.read_text(encoding="utf-8"))[
        "trash_weapon_ids"
    ] == ["model_update"]


def test_ensure_custom_stat_ids_assigns_missing(manager):
    """旧配置中缺失的自定义基质 ID 会被补齐，且顺序即迁移映射的下标。"""
    manager.update_from_dict(
        {
            "treasure_essence_stats": [
                {"name": "A", "attribute": "a1", "secondary": None, "skill": None},
                {"name": "B", "attribute": "a2", "secondary": None, "skill": None},
            ]
        }
    )

    stats = manager.get_user_setting().treasure_essence_stats
    ids = manager.get_custom_stat_ids()
    assert all(s.id for s in stats)
    assert len(set(ids)) == 2
    assert ids == [stats[0].id, stats[1].id]


def test_ensure_custom_stat_ids_preserves_existing(manager):
    """已有 ID 不被改写：profile 中的引用依赖它保持稳定。"""
    manager.update_from_dict(
        {
            "treasure_essence_stats": [
                {"id": "fixed", "name": "A", "attribute": "a1"},
            ]
        }
    )
    assert manager.get_custom_stat_ids() == ["fixed"]

    # 再次写入（例如用户改了名称）不应换 ID
    manager.update_from_dict(
        {
            "treasure_essence_stats": [
                {"id": "fixed", "name": "改名后", "attribute": "a1"},
            ]
        }
    )
    assert manager.get_custom_stat_ids() == ["fixed"]


def test_ensure_custom_stat_ids_dedupes(manager):
    """手工编辑造成的重复 ID 会被重新分配，避免两个条目互相顶替。"""
    manager.update_from_dict(
        {
            "treasure_essence_stats": [
                {"id": "dup", "name": "A"},
                {"id": "dup", "name": "B"},
            ]
        }
    )
    ids = manager.get_custom_stat_ids()
    assert len(set(ids)) == 2
    assert ids[0] == "dup"


def test_reset_to_default(manager, settings_file):
    """测试 reset_to_default 将配置重置为默认值并保存到磁盘。"""
    manager.update_from_dict(
        {
            "trash_weapon_ids": ["w1", "w2"],
            "treasure_essence_stats": [
                {"name": "自定义", "attribute": "atk", "secondary": None, "skill": None}
            ],
            "high_level_treasure_enabled": True,
        }
    )

    returned = manager.reset_to_default()

    # 返回值与内存均为默认配置
    assert returned == UserSetting()
    assert manager.get_user_setting() == UserSetting()
    # 磁盘已落默认值
    data = json.loads(settings_file.read_text(encoding="utf-8"))
    assert data["version"] == UserSetting._VERSION
    assert data["trash_weapon_ids"] == []
    assert data["treasure_essence_stats"] == []
    assert data["high_level_treasure_enabled"] is False


def test_update_from_dict_invalid_data(manager):
    """测试 update_from_dict 在提供无效数据时抛出异常。"""
    with pytest.raises(ValidationError):
        manager.update_from_dict({"trash_weapon_ids": "not a list"})


def test_config_migration_invalid_version():
    """测试无效版本号迁移失败"""
    from endfield_essence_recognizer.schemas.user_setting import UserSetting

    # 负数版本
    with pytest.raises(ValueError, match="无效的配置版本"):
        UserSetting.migrate_from_old_version({"version": -1})

    # 未来版本
    with pytest.raises(ValueError, match="配置文件版本过高"):
        UserSetting.migrate_from_old_version({"version": 999})


def test_load_user_setting_with_migration(manager, settings_file):
    """测试加载旧版本配置时自动迁移"""
    old_config = {
        "version": 3,
        "trash_weapon_ids": ["old_weapon"],
        "treasure_essence_stats": [],
        "treasure_action": "lock",
        "trash_action": "unlock",
        "non_five_star_behavior": "process",
        "high_level_treasure_enabled": False,
        "high_level_treasure_attribute_threshold": 3,
        "high_level_treasure_secondary_threshold": 3,
        "high_level_treasure_skill_threshold": 3,
        "auto_page_flip": True,
    }
    settings_file.write_text(json.dumps(old_config), encoding="utf-8")

    manager.load_user_setting()

    # 验证迁移成功
    setting = manager.get_user_setting()
    assert setting.version == UserSetting._VERSION
    assert setting.trash_weapon_ids == ["old_weapon"]
    assert setting.update_mirror == "github"
    assert setting.update_proxy == ""

    # 验证新版本已保存到文件
    saved_data = json.loads(settings_file.read_text(encoding="utf-8"))
    assert saved_data["version"] == UserSetting._VERSION
    assert saved_data["update_mirror"] == "github"


def test_user_setting_schema_stability():
    """检测 UserSetting schema 变更，提醒开发者更新迁移逻辑"""
    expected_fields = {
        "version",
        "trash_weapon_ids",
        "treasure_essence_stats",
        "treasure_essence_match_mode",
        "treasure_action",
        "trash_action",
        "non_five_star_behavior",
        "high_level_treasure_enabled",
        "high_level_treasure_attribute_threshold",
        "high_level_treasure_secondary_threshold",
        "high_level_treasure_skill_threshold",
        "high_level_treasure_match_mode",
        "high_level_treasure_sum_threshold",
        "high_level_treasure_sum_mode",
        "high_level_treasure_sum_weighted_threshold",
        "high_level_treasure_sum_grease_threshold",
        "high_level_treasure_only_check_attribute",
        "high_level_treasure_only_check_secondary",
        "high_level_treasure_only_check_skill",
        "high_level_treasure_only_require_all_entries",
        "high_level_treasure_only_require_all_stat_types",
        "high_level_treasure_any_require_all_stat_types",
        "high_level_treasure_sum_require_all_stat_types",
        "non_five_star_separate_high_level_settings",
        "non_five_star_high_level_attribute_threshold",
        "non_five_star_high_level_secondary_threshold",
        "non_five_star_high_level_skill_threshold",
        "non_five_star_high_level_match_mode",
        "non_five_star_high_level_sum_threshold",
        "non_five_star_high_level_sum_mode",
        "non_five_star_high_level_sum_weighted_threshold",
        "non_five_star_high_level_sum_grease_threshold",
        "non_five_star_high_level_only_check_attribute",
        "non_five_star_high_level_only_check_secondary",
        "non_five_star_high_level_only_check_skill",
        "non_five_star_high_level_only_require_all_entries",
        "non_five_star_high_level_only_require_all_stat_types",
        "non_five_star_high_level_any_require_all_stat_types",
        "non_five_star_high_level_sum_require_all_stat_types",
        "same_type_treasure_limit_enabled",
        "same_type_treasure_limit",
        "same_type_group_mode",
        "same_type_keep_best",
        "same_type_keep_best_mode",
        "same_type_non_downgrade_filter",
        "redundant_cleanup_enabled",
        "redundant_cleanup_trigger",
        "redundant_action",
        "auto_page_flip",
        "fix_grid_row_offset_after_page_flip",
        "fix_page_flip_overscroll",
        "scan_click_delay_ms_windows",
        "scan_click_delay_ms_cloud",
        "skip_locked_essence",
        "skip_deprecated_essence",
        "sound_enabled",
        "sound_volume",
        "start_sound_enabled",
        "stop_sound_enabled",
        "complete_sound_enabled",
        "start_sound",
        "stop_sound",
        "complete_sound",
        "window_size_mode",
        "window_width",
        "window_height",
        "window_last_width",
        "window_last_height",
        "update_mirror",
        "update_flow",
        "update_github_mirror",
        "update_proxy",
        "update_mirrorchyan_res_id",
        "update_mirrorchyan_cdk",
        "update_mirrorchyan_user_agent",
    }

    actual_fields = set(UserSetting.model_fields.keys())

    # 如果字段变化，测试失败并提示
    assert actual_fields == expected_fields, (
        f"UserSetting schema 已变更！\n"
        f"新增字段: {actual_fields - expected_fields}\n"
        f"删除字段: {expected_fields - actual_fields}\n"
        f"请执行以下步骤：\n"
        f"1. 查已有提交，确认本轮未发布 release 是否已经升级过 schema 版本\n"
        f"2. 尚未升级：递增 UserSetting._VERSION 并新增迁移；已升级：把新字段默认值\n"
        f"   补进本轮已有的迁移函数，不要重复递增版本号\n"
        f"3. 迁移测试覆盖新增字段的默认值\n"
        f"4. 更新此测试的 expected_fields"
    )


def test_essence_stats_schema_stability():
    """检测 EssenceStats schema 变更，提醒开发者更新迁移逻辑"""
    from endfield_essence_recognizer.schemas.user_setting import EssenceStats

    expected_fields = {
        "id",
        "name",
        "attribute",
        "secondary",
        "skill",
        "no_prompt_switch",
    }

    actual_fields = set(EssenceStats.model_fields.keys())

    assert actual_fields == expected_fields, (
        f"EssenceStats schema 已变更！\n"
        f"新增字段: {actual_fields - expected_fields}\n"
        f"删除字段: {expected_fields - actual_fields}\n"
        f"请执行以下步骤：\n"
        f"1. 更新 UserSetting._VERSION\n"
        f"2. 在 _migrate_v{UserSetting._VERSION - 1}_to_v{UserSetting._VERSION}() 添加迁移逻辑\n"
        f"3. 添加对应的迁移测试\n"
        f"4. 更新此测试的 expected_fields"
    )


def test_config_migration_chain_v2_to_current():
    """测试跨版本链式迁移：v2 → 当前版本（早期 v2，缺少后期新增字段）

    注意：此测试主要验证迁移链的完整性，不验证所有字段的默认值。
    字段遗漏检测由 test_migration_sets_all_required_fields 负责。
    """
    early_v2_config = {
        "version": 2,
        "trash_weapon_ids": ["weapon_v2"],
        "treasure_essence_stats": [
            {"attribute": "atk", "secondary": None, "skill": "fire"}
        ],
        "treasure_action": "lock",
        "trash_action": "unlock",
        "high_level_treasure_enabled": False,
        "high_level_treasure_attribute_threshold": 3,
        "high_level_treasure_secondary_threshold": 3,
        "high_level_treasure_skill_threshold": 3,
        # 早期 v2 没有 non_five_star_behavior 和 auto_page_flip
    }

    migrated = UserSetting.migrate_from_old_version(early_v2_config)

    # 验证迁移链完整性
    assert migrated.version == UserSetting._VERSION

    # 验证旧数据保留
    assert migrated.trash_weapon_ids == ["weapon_v2"]
    assert len(migrated.treasure_essence_stats) == 1
    assert migrated.treasure_essence_stats[0].attribute == "atk"

    # 验证关键字段的默认值（只验证几个代表性字段）
    assert migrated.non_five_star_behavior == "process"
    assert migrated.auto_page_flip is True
    assert migrated.fix_grid_row_offset_after_page_flip is True
    assert migrated.fix_page_flip_overscroll is False
    assert migrated.scan_click_delay_ms_windows == 300
    assert migrated.scan_click_delay_ms_cloud == 300
    assert migrated.update_mirror == "github"
    assert migrated.update_flow == "github"
    assert migrated.treasure_essence_match_mode == "all"


def test_migrations_completeness():
    """测试 _MIGRATIONS 字典完整性，确保所有中间版本都有迁移函数"""
    current_version = UserSetting._VERSION
    migrations = UserSetting._MIGRATIONS

    # 检查从版本 2 到当前版本的所有迁移路径
    for v in range(2, current_version):
        assert v in migrations, (
            f"缺少迁移函数：v{v} → v{v + 1}\n"
            f"请在 UserSetting 中添加 _migrate_v{v}_to_v{v + 1} 方法"
        )


def test_migration_sets_all_required_fields():
    """测试迁移函数是否为所有新增字段设置了默认值

    从最旧版本（v2）迁移到当前版本后，所有字段都应该有值。
    这个测试确保迁移函数不会遗漏任何字段。

    注意：由于 Pydantic 模型有默认值，即使迁移函数没有设置字段，
    模型也会使用默认值。所以这个测试检查的是迁移后的字典是否包含所有字段，
    而不是检查字段的值。

    - v1→v2: 基础字段（trash_weapon_ids, treasure_essence_stats, treasure_action, trash_action, high_level_treasure_*）
    """
    # 最简化的 v2 配置（只有必需字段）
    minimal_v2_config = {
        "version": 2,
        "trash_weapon_ids": [],
        "treasure_essence_stats": [],
        "treasure_action": "lock",
        "trash_action": "unlock",
        "high_level_treasure_enabled": False,
        "high_level_treasure_attribute_threshold": 3,
        "high_level_treasure_secondary_threshold": 3,
        "high_level_treasure_skill_threshold": 3,
    }

    # 先手动执行迁移函数，检查迁移后的字典
    from copy import deepcopy

    migrated_data = deepcopy(minimal_v2_config)

    # 执行所有迁移函数
    for version in range(2, UserSetting._VERSION):
        migration_func = UserSetting._MIGRATIONS.get(version)
        if migration_func:
            migration_func(migrated_data)

    # 检查迁移后的字典是否包含所有期望的字段
    expected_fields = set(UserSetting.model_fields.keys())
    actual_fields = set(migrated_data.keys())

    # 排除 version 字段，因为它在迁移过程中会被更新
    expected_fields.discard("version")
    actual_fields.discard("version")

    missing_fields = expected_fields - actual_fields
    assert not missing_fields, (
        f"迁移函数遗漏了以下字段: {missing_fields}\n"
        f"请在相应的迁移函数中添加 data.setdefault() 调用"
    )

    # 验证迁移后的配置可以正确解析
    migrated = UserSetting.migrate_from_old_version(minimal_v2_config)

    # 验证关键字段的默认值
    assert migrated.version == UserSetting._VERSION

    # v2→v3 补充的字段
    assert migrated.non_five_star_behavior == "process"
    assert migrated.auto_page_flip is True

    # v3→v4 补充的字段
    assert migrated.update_mirror == "github"
    assert migrated.update_proxy == ""

    # v4→v5 补充的字段（Mirror 酱配置）
    assert migrated.update_mirrorchyan_res_id == ""
    assert migrated.update_mirrorchyan_cdk == ""
    assert migrated.update_mirrorchyan_user_agent == "EER_APP"
    assert migrated.update_flow == "github"
    assert migrated.update_github_mirror == "github"

    # v5→v6 补充的字段（宝藏基质匹配和同类型限制）
    assert migrated.treasure_essence_match_mode == "all"
    assert migrated.high_level_treasure_match_mode == "any"
    assert migrated.high_level_treasure_sum_threshold == 6
    assert migrated.high_level_treasure_only_check_attribute is True
    assert migrated.high_level_treasure_only_check_secondary is True
    assert migrated.high_level_treasure_only_check_skill is True
    assert migrated.same_type_treasure_limit_enabled is True
    assert migrated.same_type_treasure_limit == 1
    assert migrated.same_type_group_mode == "by_weapon"
    assert migrated.same_type_keep_best is True
    assert migrated.fix_grid_row_offset_after_page_flip is True
    assert migrated.fix_page_flip_overscroll is False

    # v5→v6 补充的字段（非无瑕基质专用的高等级判定设置）
    assert migrated.non_five_star_separate_high_level_settings is False
    assert migrated.non_five_star_high_level_attribute_threshold == 3
    assert migrated.non_five_star_high_level_secondary_threshold == 3
    assert migrated.non_five_star_high_level_skill_threshold == 3
    assert migrated.non_five_star_high_level_match_mode == "any"
    assert migrated.non_five_star_high_level_sum_threshold == 6
    assert migrated.non_five_star_high_level_only_check_attribute is True
    assert migrated.non_five_star_high_level_only_check_secondary is True
    assert migrated.non_five_star_high_level_only_check_skill is True

    # v6→v7 补充的字段（留大弃小等级比较方式）
    assert migrated.same_type_keep_best_mode == "sum"

    # v8→v9 补充的字段（冗余清理，默认关闭）
    assert migrated.redundant_cleanup_enabled is False
    assert migrated.redundant_cleanup_trigger == "scan_complete"
    assert migrated.redundant_action == "deprecate"

    # v9→v10 补充的字段（扫描前跳过已处理过的基质，默认关闭）
    assert migrated.skip_locked_essence is False
    assert migrated.skip_deprecated_essence is False

    # v10→v11 补充的字段（窗口大小，默认记住上次关闭时的大小）
    assert migrated.window_size_mode == "remember"
    assert migrated.window_width == 1600
    assert migrated.window_height == 900
    assert migrated.window_last_width == 1600
    assert migrated.window_last_height == 900

    # v11→v12 补充的字段（「仅」模式的严格判定开关 + 「三项相加」的折算方式）
    assert migrated.high_level_treasure_only_require_all_entries is False
    assert migrated.non_five_star_high_level_only_require_all_entries is False
    assert migrated.high_level_treasure_only_require_all_stat_types is False
    assert migrated.non_five_star_high_level_only_require_all_stat_types is False
    assert migrated.high_level_treasure_any_require_all_stat_types is False
    assert migrated.high_level_treasure_sum_require_all_stat_types is False
    assert migrated.non_five_star_high_level_any_require_all_stat_types is False
    assert migrated.non_five_star_high_level_sum_require_all_stat_types is False
    assert migrated.high_level_treasure_sum_mode == "level"
    assert migrated.high_level_treasure_sum_weighted_threshold == 12
    assert migrated.high_level_treasure_sum_grease_threshold == 180
    assert migrated.non_five_star_high_level_sum_mode == "level"
    assert migrated.non_five_star_high_level_sum_weighted_threshold == 12
    assert migrated.non_five_star_high_level_sum_grease_threshold == 180

    # 同属 v11→v12 的提示音字段（开始/停止默认开启并沿用原音效，完成音默认关闭）
    assert migrated.sound_enabled is True
    assert migrated.sound_volume == 100
    assert migrated.start_sound_enabled is True
    assert migrated.stop_sound_enabled is True
    assert migrated.complete_sound_enabled is False
    assert migrated.start_sound == "enable"
    assert migrated.stop_sound == "disable"
    assert migrated.complete_sound == "audio1"
    assert migrated.scan_click_delay_ms_windows == 300
    assert migrated.scan_click_delay_ms_cloud == 300


def test_migrate_v11_to_v12_adds_strict_and_sum_settings():
    """v11 → v12：严格开关默认关闭、相加方式默认按等级相加，既有设置不受影响。"""
    migrated = UserSetting.migrate_from_old_version(
        {
            "version": 11,
            "high_level_treasure_match_mode": "only",
            "non_five_star_high_level_match_mode": "only",
            "high_level_treasure_only_check_skill": False,
            "high_level_treasure_sum_threshold": 9,
        }
    )

    assert migrated.version == UserSetting._VERSION
    assert migrated.high_level_treasure_only_require_all_entries is False
    assert migrated.non_five_star_high_level_only_require_all_entries is False
    assert migrated.high_level_treasure_only_require_all_stat_types is False
    assert migrated.non_five_star_high_level_only_require_all_stat_types is False
    assert migrated.high_level_treasure_any_require_all_stat_types is False
    assert migrated.high_level_treasure_sum_require_all_stat_types is False
    assert migrated.non_five_star_high_level_any_require_all_stat_types is False
    assert migrated.non_five_star_high_level_sum_require_all_stat_types is False
    assert migrated.high_level_treasure_sum_mode == "level"
    assert migrated.high_level_treasure_sum_weighted_threshold == 12
    assert migrated.high_level_treasure_sum_grease_threshold == 180
    assert migrated.non_five_star_high_level_sum_mode == "level"
    assert migrated.sound_enabled is True
    assert migrated.sound_volume == 100
    assert migrated.complete_sound_enabled is False
    assert migrated.start_sound == "enable"
    assert migrated.stop_sound == "disable"
    assert migrated.complete_sound == "audio1"
    assert migrated.scan_click_delay_ms_windows == 300
    assert migrated.scan_click_delay_ms_cloud == 300
    # 既有设置原样保留
    assert migrated.high_level_treasure_match_mode == "only"
    assert migrated.high_level_treasure_only_check_skill is False
    assert migrated.high_level_treasure_sum_threshold == 9


def test_scan_click_delay_defaults_and_bounds():
    """两类窗口的点击延迟默认沿用 300ms，只接受 0~5000 毫秒。"""
    fields = ("scan_click_delay_ms_windows", "scan_click_delay_ms_cloud")
    assert UserSetting().scan_click_delay_ms_windows == 300
    assert UserSetting().scan_click_delay_ms_cloud == 300

    for field in fields:
        for value in (0, 5000):
            assert getattr(UserSetting(**{field: value}), field) == value
        for invalid in (-1, 5001):
            with pytest.raises(ValidationError):
                UserSetting(**{field: invalid})


@pytest.mark.parametrize("from_version", range(2, UserSetting._VERSION))
def test_migration_force_disables_page_flip_overscroll(from_version):
    """v12 起前端不再提供滚动过量修正开关，任何旧版本迁移后都应为关闭。"""
    migrated = UserSetting.migrate_from_old_version(
        {
            "version": from_version,
            "fix_page_flip_overscroll": True,
        }
    )

    assert migrated.version == UserSetting._VERSION
    assert migrated.fix_page_flip_overscroll is False


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("high_level_treasure_sum_threshold", 19),
        ("high_level_treasure_sum_weighted_threshold", 217),
        ("high_level_treasure_sum_grease_threshold", 2731),
        ("non_five_star_high_level_sum_threshold", 19),
        ("non_five_star_high_level_sum_weighted_threshold", 217),
        ("non_five_star_high_level_sum_grease_threshold", 2731),
        ("high_level_treasure_sum_weighted_threshold", -1),
        ("high_level_treasure_sum_grease_threshold", -1),
    ],
)
def test_sum_threshold_rejects_unattainable_values(field, value):
    """相加阈值只接受可达区间：越界值会让该模式静默失效（永远非宝藏）。"""
    with pytest.raises(ValidationError):
        UserSetting(**{field: value})


def test_sum_threshold_accepts_full_attainable_range():
    """0 分（三项全 +1）与三个非技能词条 +6 的满档分数都必须可选。"""
    setting = UserSetting(
        high_level_treasure_sum_weighted_threshold=0,
        high_level_treasure_sum_grease_threshold=0,
        non_five_star_high_level_sum_weighted_threshold=0,
        non_five_star_high_level_sum_grease_threshold=0,
    )
    assert setting.high_level_treasure_sum_weighted_threshold == 0
    assert setting.high_level_treasure_sum_grease_threshold == 0

    upper = UserSetting(
        high_level_treasure_sum_threshold=18,
        high_level_treasure_sum_weighted_threshold=216,
        high_level_treasure_sum_grease_threshold=2730,
        non_five_star_high_level_sum_threshold=18,
        non_five_star_high_level_sum_weighted_threshold=216,
        non_five_star_high_level_sum_grease_threshold=2730,
    )
    assert upper.high_level_treasure_sum_threshold == 18
    assert upper.high_level_treasure_sum_weighted_threshold == 216
    assert upper.high_level_treasure_sum_grease_threshold == 2730
    assert upper.non_five_star_high_level_sum_threshold == 18
    assert upper.non_five_star_high_level_sum_weighted_threshold == 216
    assert upper.non_five_star_high_level_sum_grease_threshold == 2730


def test_sum_threshold_upper_bounds_match_attainable_max():
    """上限必须正好等于折算表能算出的最高分，避免两份数字各自漂移。

    「三项相加」允许同类型多词条，非技能词条都能到 +6；不能只按
    「基础 +6、附加 +6、技能 +3」的 15/177/2240 当上限。折算表在
    `core/scanner/evaluate.py`，阈值上限在 schema 里用字面量声明；这条测试
    把两者钉在一起：上限既不能高于最高分（否则该模式静默失效），也不能
    低于最高分（否则用户无法表达「只要满分」）。
    """
    from endfield_essence_recognizer.core.scanner.evaluate import (
        _grease_sum,
        _weighted_sum,
    )
    from endfield_essence_recognizer.game_data.models.v2 import StatType

    best_types = [
        StatType.ATTRIBUTE,
        StatType.SECONDARY,
        StatType.SECONDARY,
    ]
    best_levels = (6, 6, 6)

    def upper_bound(field_name: str) -> int:
        metadata = UserSetting.model_fields[field_name].metadata
        bounds = [item.le for item in metadata if hasattr(item, "le")]
        assert bounds, f"{field_name} 没有上限约束"
        return bounds[0]

    assert upper_bound("high_level_treasure_sum_threshold") == sum(best_levels)
    assert upper_bound("high_level_treasure_sum_weighted_threshold") == int(
        _weighted_sum(best_levels, best_types)
    )
    assert upper_bound("high_level_treasure_sum_grease_threshold") == int(
        _grease_sum(best_levels, best_types)
    )
    assert upper_bound("non_five_star_high_level_sum_threshold") == sum(best_levels)
    assert upper_bound("non_five_star_high_level_sum_weighted_threshold") == int(
        _weighted_sum(best_levels, best_types)
    )
    assert upper_bound("non_five_star_high_level_sum_grease_threshold") == int(
        _grease_sum(best_levels, best_types)
    )


@pytest.mark.parametrize("from_version", range(2, UserSetting._VERSION))
def test_migration_preserves_existing_settings(from_version):
    """从任意旧版本迁移到当前版本，既有设置都不应被迁移逻辑覆盖。

    逐版本手写用例只覆盖了部分步骤，这里对每个入口版本统一断言：迁移后落在当前
    版本，且已经带值的字段原样保留（有意强制关闭的
    `fix_page_flip_overscroll` 除外）。各版本新增字段的默认值由
    `test_migration_sets_all_required_fields` 负责。
    """
    migrated = UserSetting.migrate_from_old_version(
        {
            "version": from_version,
            "trash_weapon_ids": ["w1"],
            "same_type_treasure_limit": 2,
            "redundant_cleanup_trigger": "always",
            "scan_click_delay_ms_windows": 450,
            "scan_click_delay_ms_cloud": 650,
        }
    )

    assert migrated.version == UserSetting._VERSION
    assert migrated.trash_weapon_ids == ["w1"]
    assert migrated.same_type_treasure_limit == 2
    assert migrated.redundant_cleanup_trigger == "always"
    assert migrated.scan_click_delay_ms_windows == 450
    assert migrated.scan_click_delay_ms_cloud == 650


def test_remember_window_size_persists_size(manager, settings_file):
    """记住模式下把窗口尺寸写回配置，其余设置保持不变。"""
    manager.load_user_setting()
    manager.update_from_dict(
        {"window_size_mode": "remember", "trash_weapon_ids": ["w1"]}
    )

    manager.remember_window_size(1280, 720)

    data = json.loads(settings_file.read_text(encoding="utf-8"))
    assert data["window_last_width"] == 1280
    assert data["window_last_height"] == 720
    assert data["trash_weapon_ids"] == ["w1"]


def test_remember_window_size_skips_before_load(manager, settings_file):
    """配置尚未加载时不写盘，避免用内存里的默认值覆盖用户配置。"""
    manager.remember_window_size(1280, 720)

    assert not settings_file.exists()


def test_remember_window_size_skips_other_modes(manager, settings_file):
    """非记住模式不覆盖用户显式设定的尺寸。"""
    manager.load_user_setting()
    manager.update_from_dict(
        {
            "window_size_mode": "custom",
            "window_width": 1000,
            "window_height": 700,
            "window_last_width": 1600,
            "window_last_height": 900,
        }
    )

    manager.remember_window_size(1280, 720)

    data = json.loads(settings_file.read_text(encoding="utf-8"))
    assert data["window_last_width"] == 1600
    assert data["window_last_height"] == 900


def test_remember_window_size_clamps_out_of_range(manager, settings_file):
    """写回前钳制尺寸，避免写出下次加载会让整份配置校验失败的值。"""
    manager.load_user_setting()
    manager.update_from_dict({"window_size_mode": "remember"})

    manager.remember_window_size(10, 999999)

    data = json.loads(settings_file.read_text(encoding="utf-8"))
    assert data["window_last_width"] == 400
    assert data["window_last_height"] == 10000


def test_remember_window_size_skips_unchanged_size(manager, settings_file):
    """尺寸未变化时不重复写盘。"""
    manager.load_user_setting()
    manager.update_from_dict(
        {
            "window_size_mode": "remember",
            "window_last_width": 1280,
            "window_last_height": 720,
        }
    )
    old_time = 1_000_000_000
    os.utime(settings_file, (old_time, old_time))

    manager.remember_window_size(1280, 720)

    assert settings_file.stat().st_mtime == old_time


def test_update_from_user_setting_keeps_recorded_window_size(manager, settings_file):
    """客户端提交的整份配置不能覆盖程序记录的上次窗口尺寸。"""
    manager.load_user_setting()
    manager.update_from_dict(
        {
            "window_size_mode": "remember",
            "window_last_width": 1280,
            "window_last_height": 720,
        }
    )

    # 客户端拿到的旧快照里是默认尺寸
    manager.update_from_user_setting(UserSetting())

    saved = json.loads(settings_file.read_text(encoding="utf-8"))
    assert saved["window_last_width"] == 1280
    assert saved["window_last_height"] == 720
    assert manager.get_user_setting().window_last_width == 1280


def test_invalid_window_settings_keep_other_settings(manager, settings_file):
    """手改坏的窗口字段只影响窗口本身，不会让整份配置被判为非法。"""
    settings_file.write_text(
        json.dumps(
            {
                "version": UserSetting._VERSION,
                "trash_weapon_ids": ["w1"],
                "window_size_mode": "remeber",
                "window_width": 10,
                "window_height": "720",
            }
        ),
        encoding="utf-8",
    )

    manager.load_user_setting()

    setting = manager.get_user_setting()
    assert setting.trash_weapon_ids == ["w1"]
    assert setting.window_size_mode == "remember"
    assert setting.window_width == 400
    # 类型不符的一维回落到默认值
    assert setting.window_height == 900
    # 没有备份文件，说明走的是归一化而不是「非法配置 → 重置」
    assert list(settings_file.parent.glob("*.backup.*.json")) == []


def test_legacy_cn_update_mirror_normalizes_to_yituliu_flow():
    setting = UserSetting.model_validate(
        {
            "version": UserSetting._VERSION,
            "update_mirror": "cn",
        }
    )

    assert setting.update_flow == "cn_yituliu"
    assert setting.update_mirror == "github"
    assert setting.update_github_mirror == "github"


def test_frontend_config_version_matches_backend():
    """确保前端 settings.vue 中的 config version 与后端 UserSetting._VERSION 一致。

    前端发送的 version 字段必须和后端校验的版本号匹配，否则配置将无法保存。
    如果此测试失败，请同步更新 frontend/src/pages/settings.vue 中的 version 值。
    """
    import re
    from pathlib import Path

    settings_vue = (
        Path(__file__).resolve().parent.parent
        / "frontend"
        / "src"
        / "pages"
        / "settings.vue"
    )
    assert settings_vue.exists(), f"找不到前端设置页面: {settings_vue}"

    content = settings_vue.read_text(encoding="utf-8")

    # 从 config computed 中提取 version: <number>
    # 匹配 return { version: N, ... } 内的 version 字段
    match = re.search(r"return\s*\{[^}]*version:\s*(\d+)", content)
    assert match, (
        "无法从 settings.vue 的 config computed 中提取 version 字段，"
        "请检查模板格式是否变更"
    )

    frontend_version = int(match.group(1))
    backend_version = UserSetting._VERSION

    assert frontend_version == backend_version, (
        f"前后端配置版本不一致！前端 version={frontend_version}，后端 _VERSION={backend_version}\n"
        f"请将 frontend/src/pages/settings.vue 中的 version 改为 {backend_version}，"
        f"或更新 UserSetting._VERSION 以匹配前端。"
    )
