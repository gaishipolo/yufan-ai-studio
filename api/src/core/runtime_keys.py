"""跨模块共享的运行时配置键名。

键名写在**一个**地方：运维模块写它、任务模块读它。两边各写一份字符串
迟早会漂，漂了的表现是「运维页显示已保存、卡片却没变」——那是最难查的一种。
"""

#: 任务中心卡片显示哪些标签，同时决定「按标签筛选」的一级维度。
#: 值是**一级标签 id** 的逗号分隔串，空串 = 不过滤（显示与筛选都用全部已用维度）。
#:
#: 存 id 不存名字：同一个名字可能挂在两个维度下（「正面图」在产品、在角色下
#: 各有一个），改名也会让老配置指向别的东西。id 不会。
TASK_CARD_TAG_DIMENSIONS = "TASK_CARD_TAG_DIMENSIONS"


def parse_dimension_ids(value: str) -> tuple[str, ...]:
    """把配置值解析成一级标签 id 列表（去空白、去空项、保序去重）。

    保序：运维页勾选的顺序就是返回的顺序，界面上「已选」那一行不会因为
    一次重读而变。
    """
    seen: dict[str, None] = {}
    for part in value.split(","):
        item = part.strip()
        if item:
            seen.setdefault(item, None)
    return tuple(seen)
