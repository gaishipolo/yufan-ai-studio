"""混剪页面骨架：页面码与路由必须先于任何接口存在。"""

from modules.mixcut import module


def test_mixcut_declares_four_pages_with_stable_codes() -> None:
    assert [(page.code, page.route) for page in module.pages] == [
        ("page:mixcut-assets", "/mixcut/assets"),
        ("page:mixcut-create", "/mixcut/create"),
        ("page:mixcut-tasks", "/mixcut/tasks"),
        ("page:mixcut-review", "/mixcut/review"),
    ]


def test_mixcut_pages_do_not_share_codes_or_routes() -> None:
    codes = [page.code for page in module.pages]
    routes = [page.route for page in module.pages]
    assert len(set(codes)) == len(codes)
    assert len(set(routes)) == len(routes)