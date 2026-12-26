"""页面注册表。

每个面板是 ``ui/pages/`` 下的独立模块，暴露 ``build(parent, state=None) -> ttk.Frame``
（``state`` 为全局共享的 ``AppState``，可选）。
新增页面：新建模块（可选 ``TITLE``）+ 在 ``PAGE_LIST`` 加一行模块路径，
``ui/app.py`` 不需要改动。页面加载失败会显示错误页签，不影响其它页签。
"""

PAGE_LIST = [
    "ui.pages.wordlist_editor",
    "ui.pages.name_candidates_page",
    "ui.pages.quote_candidates_page",
    "ui.pages.speaker_alias_page",
    "ui.pages.special_format_page",
    "ui.pages.runner_page",
    "ui.pages.advanced_mode",
]
