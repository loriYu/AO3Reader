from novelcloud.modules.naming import build_name, versioned_name


def test_all_version_tags_stay_out_of_filename():
    assert build_name("战败后", "山口", ["1v2 更45"], "main", "txt") == "战败后 - 山口.txt"
    assert build_name("原神 提瓦特黃油", "天野紫月", ["合集 更11"], "main", "txt") == "原神 提瓦特黃油 - 天野紫月.txt"
    assert build_name("我是你嫂嫂", "单青", ["修订版"], "main", "txt") == "我是你嫂嫂 - 单青.txt"
    assert build_name("三体", "刘慈欣", ["精校版"], "main", "txt") == "三体 - 刘慈欣.txt"


def test_versioned_name_used_only_for_old_copy():
    assert versioned_name("战败后", "山口", ["1v2 更45"], "main", "txt") == "战败后 - 山口（1v2 更45）.txt"
    assert versioned_name("战败后", "山口", [], "main", "txt") == "战败后 - 山口.txt"
