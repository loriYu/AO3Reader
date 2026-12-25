#!/usr/bin/env python3
"""NCM 2.0 UI 原型 · 无头交互自测（纯前端，不连后端 / 云盘）。

用 Playwright 驱动系统 Chromium，走查导航、统计入口、列表搜索 / 筛选 / 排序 /
分页、详情跳转、主题切换、布局切换、模式切换、主题编辑器弹窗。

本轮新增：首页作者 / 标签分布计数与列表穿透、作者 × 标签 × 完结 / 归档 /
云端组合筛选、生效筛选徽标单项清除与全部清除、空结果与分页。
仅操作内嵌演示数据；不触发任何真实上传 / 下载 / 删除 / 归档 / 同步。
"""
import sys
from collections import Counter
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765/index.html"
failures = []


def check(name, cond, detail=""):
    tag = "PASS" if cond else "FAIL"
    print(f"[{tag}] {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        failures.append(name)


def lib_authors(page):
    return [td.inner_text() for td in page.locator(
        "tbody tr.clickable td:nth-child(2)").all()]


def lib_titles(page):
    return [td.inner_text() for td in page.locator(
        "tbody tr.clickable td:nth-child(1)").all()]


def lib_total(page):
    txt = page.locator(".page-head .sub").inner_text()
    return int(txt.split("共")[1].split("条")[0])


def collect_all_titles(page):
    """翻页收集当前列表全部书名（演示数据标题唯一），结束后回到第一页。"""
    titles = []
    while True:
        titles += lib_titles(page)
        nxt = page.locator('[data-action="page"][data-dir="1"]')
        if nxt.is_disabled():
            break
        nxt.click()
        page.wait_for_timeout(120)
    prev = page.locator('[data-action="page"][data-dir="-1"]')
    while not prev.is_disabled():
        prev.click()
        page.wait_for_timeout(100)
    return titles


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path="/usr/local/bin/chromium",
                                    args=["--no-sandbox", "--disable-gpu"])
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))

        # 1. 首页：统计卡 / 分布卡与导航
        page.goto(BASE + "#home")
        page.wait_for_timeout(300)

        books = page.evaluate("window.NCM_DEMO.BOOKS")

        # 期望分布（由演示数据动态计算，不写死）
        author_expect = Counter(b["author"] for b in books)
        tag_expect = Counter(t for b in books for t in b["tags"])
        book_by_title = {b["title"]: b for b in books}

        check("首页普通统计卡 10 张", page.locator(".stat-card").count() == 10,
              f"实际 {page.locator('.stat-card').count()}")
        check("首页分布卡 2 张（作者 / 标签）", page.locator(".dist-card").count() == 2,
              f"实际 {page.locator('.dist-card').count()}")
        check("导航项 7 个", page.locator(".nav-item").count() == 7,
              f"实际 {page.locator('.nav-item').count()}")

        # 2. 作者分布：名称 + 数量与演示数据一致
        author_rows = page.locator(".dist-card").first.locator(".dist-row")
        author_ui = {}
        for i in range(author_rows.count()):
            author_ui[author_rows.nth(i).locator(".dist-name").inner_text()] = \
                int(author_rows.nth(i).locator(".dist-count").inner_text())
        check("作者分布计数与数据一致",
              author_ui == dict(author_expect),
              f"UI={author_ui} 期望={dict(author_expect)}")

        # 3. 标签分布：名称 + 数量与演示数据一致
        tag_rows = page.locator(".dist-card").last.locator(".dist-row")
        tag_ui = {}
        for i in range(tag_rows.count()):
            tag_ui[tag_rows.nth(i).locator(".dist-name").inner_text()] = \
                int(tag_rows.nth(i).locator(".dist-count").inner_text())
        check("标签分布计数与数据一致",
              tag_ui == dict(tag_expect),
              f"UI={tag_ui} 期望={dict(tag_expect)}")

        # 4. 逐个作者点击穿透：列表只显示该作者，条数一致
        for name in author_expect:
            page.locator('[data-action="nav"][data-route="home"]').first.click()
            page.wait_for_timeout(120)
            row = page.locator(".dist-card").first.locator(
                f'.dist-row:has-text("{name}")')
            row.click()
            page.wait_for_timeout(150)
            check(f"作者「{name}」进入列表", page.url.endswith("#library"))
            authors = lib_authors(page)
            check(f"作者「{name}」只显示本人作品",
                  all(a == name for a in authors), f"实际 {authors}")
            check(f"作者「{name}」条数={author_expect[name]}",
                  len(authors) == author_expect[name], f"实际 {len(authors)}")
            check("作者下拉选中本人",
                  page.locator('[data-action="filter"][data-key="author"]').input_value() == name)

        # 5. 逐个标签点击穿透：列表书名均含该标签
        for tag in tag_expect:
            page.locator('[data-action="nav"][data-route="home"]').first.click()
            page.wait_for_timeout(120)
            row = page.locator(".dist-card").last.locator(
                f'.dist-row:has-text("{tag}")')
            row.click()
            page.wait_for_timeout(150)
            titles = lib_titles(page)
            ok = all(tag in book_by_title[t]["tags"] for t in titles)
            check(f"标签「{tag}」只显示含该标签作品", ok, f"实际 {titles}")
            check(f"标签「{tag}」条数={tag_expect[tag]}",
                  len(titles) == tag_expect[tag], f"实际 {len(titles)}")
            check("标签下拉选中本人",
                  page.locator('[data-action="filter"][data-key="tag"]').input_value() == tag)

        # 6. 组合筛选：作者林澈 × 完结 → 仅林澈且完结的作品
        page.locator('[data-action="nav"][data-route="library"]').first.click()
        page.wait_for_timeout(120)
        page.locator('[data-action="clear-filters"]').click()
        page.wait_for_timeout(120)
        page.locator('[data-action="filter"][data-key="author"]').select_option("林澈")
        page.locator('[data-action="filter"][data-key="status"]').select_option("completed")
        page.wait_for_timeout(150)
        combo = lib_titles(page)
        expect_combo = [b["title"] for b in books
                        if b["author"] == "林澈" and b["status"] == "completed"]
        check("作者×完结组合筛选结果一致", sorted(combo) == sorted(expect_combo),
              f"实际 {combo} 期望 {expect_combo}")
        check("组合后生效徽标 2 个", page.locator(".active-filter").count() == 2,
              f"实际 {page.locator('.active-filter').count()}")

        # 7. 单项清除：清掉完结条件，只剩作者条件
        page.locator('.filter-x[data-key="status"]').click()
        page.wait_for_timeout(150)
        check("单项清除后徽标剩 1 个", page.locator(".active-filter").count() == 1,
              f"实际 {page.locator('.active-filter').count()}")
        check("单项清除后作者条件保留",
              page.locator('[data-action="filter"][data-key="author"]').input_value() == "林澈")

        # 8. 清除全部 → 恢复完整列表
        page.locator('[data-action="clear-filters"]').click()
        page.wait_for_timeout(150)
        check("清除全部后恢复 18 条", lib_total(page) == len(books),
              f"实际 {lib_total(page)}")
        check("清除全部后无生效徽标", page.locator(".active-filter").count() == 0)

        # 8b. 五条件完整组合：作者 × 标签 × 完结 × 归档 × 云端（期望动态计算）
        def expect_match(b, f):
            if f.get("author") and b["author"] != f["author"]: return False
            if f.get("tag") and f["tag"] not in b["tags"]: return False
            if f.get("status") and b["status"] != f["status"]: return False
            if f.get("archived") and b["archived"] != f["archived"]: return False
            if f.get("cloud") and b["cloud"] != f["cloud"]: return False
            return True

        F5 = dict(author="林澈", tag="科幻", status="completed",
                  archived="yes", cloud="yes")
        page.locator('[data-action="filter"][data-key="author"]').select_option(F5["author"])
        page.locator('[data-action="filter"][data-key="tag"]').select_option(F5["tag"])
        page.locator('[data-action="filter"][data-key="status"]').select_option(F5["status"])
        page.locator('[data-action="filter"][data-key="archived"]').select_option(F5["archived"])
        page.locator('[data-action="filter"][data-key="cloud"]').select_option(F5["cloud"])
        page.wait_for_timeout(150)

        exp5 = [b["title"] for b in books if expect_match(b, F5)]
        five_titles = lib_titles(page)
        five_authors = lib_authors(page)
        check("五条件组合：总数与动态期望一致",
              lib_total(page) == len(exp5) == len(five_titles),
              f"页面={lib_total(page)} 期望={len(exp5)}")
        check("五条件组合：书名集合与动态期望一致",
              sorted(five_titles) == sorted(exp5),
              f"实际 {five_titles} 期望 {exp5}")
        check("五条件组合：每行同时满足作者条件",
              all(a == F5["author"] for a in five_authors), f"实际 {five_authors}")
        # 逐行对照 NCM_DEMO：每条结果确实同时满足其余四项条件
        rows_ok = all(expect_match(book_by_title[t], F5) for t in five_titles)
        check("五条件组合：每条结果同时满足全部五项", rows_ok)
        badge_texts = page.evaluate(
            "[...document.querySelectorAll('.active-filter')]"
            ".map(e => e.textContent.replace('×','').trim())")
        check("五条件组合：生效徽标 5 个",
              page.locator(".active-filter").count() == 5,
              f"实际 {page.locator('.active-filter').count()}")
        check("五条件组合：徽标文案正确",
              sorted(badge_texts) == sorted(["林澈", "科幻", "完结", "已归档", "已备份"]),
              f"实际 {badge_texts}")

        # 8b-1. 单项清除标签条件：其余四项保留，结果收敛到四条件期望
        page.locator('.filter-x[data-key="tag"]').click()
        page.wait_for_timeout(150)
        F4 = {k: v for k, v in F5.items() if k != "tag"}
        exp4 = [b["title"] for b in books if expect_match(b, F4)]
        four_titles = lib_titles(page)
        check("清除标签后徽标剩 4 个", page.locator(".active-filter").count() == 4,
              f"实际 {page.locator('.active-filter').count()}")
        check("清除标签后结果与四条件期望一致",
              sorted(four_titles) == sorted(exp4), f"实际 {four_titles} 期望 {exp4}")
        check("清除标签后作者条件仍保留",
              page.locator('[data-action="filter"][data-key="author"]').input_value() == F5["author"])
        check("清除标签后完结条件仍保留",
              page.locator('[data-action="filter"][data-key="status"]').input_value() == F5["status"])
        check("清除标签后归档条件仍保留",
              page.locator('[data-action="filter"][data-key="archived"]').input_value() == F5["archived"])
        check("清除标签后云端条件仍保留",
              page.locator('[data-action="filter"][data-key="cloud"]').input_value() == F5["cloud"])

        # 8b-2. 五条件组合后“清除全部”：总数 / 书名集合 / 徽标 / 五控件全部复位
        page.locator('[data-action="clear-filters"]').click()
        page.wait_for_timeout(150)
        full_titles = [b["title"] for b in books]
        all_titles = collect_all_titles(page)
        check("清除全部后总数恢复为演示数据总数",
              lib_total(page) == len(books), f"实际 {lib_total(page)} 期望 {len(books)}")
        check("清除全部后书名集合恢复完整演示数据集合",
              sorted(all_titles) == sorted(full_titles),
              f"实际 {len(all_titles)} 期望 {len(full_titles)}")
        check("清除全部后生效徽标为 0", page.locator(".active-filter").count() == 0)
        for ctrl in ("author", "tag", "status", "archived", "cloud"):
            check(f"清除全部后「{ctrl}」控件恢复默认",
                  page.locator(f'[data-action="filter"][data-key="{ctrl}"]').input_value() == "all")

        # 9. 空结果：作者陈糯 × 标签悬疑（无交集）
        page.locator('[data-action="filter"][data-key="author"]').select_option("陈糯")
        page.locator('[data-action="filter"][data-key="tag"]').select_option("悬疑")
        page.wait_for_timeout(150)
        check("无交集组合显示空提示", page.locator(".empty").count() == 1)
        check("空结果无数据行", len(lib_titles(page)) == 0)
        page.locator('[data-action="clear-filters"]').click()
        page.wait_for_timeout(120)

        # 10. 点“完结”统计卡 → 带筛选进列表（原有用例保留）
        page.locator('[data-action="nav"][data-route="home"]').first.click()
        page.wait_for_timeout(120)
        page.locator('[data-action="goto-library"][data-filter]').first.click()
        page.wait_for_timeout(200)
        check("统计卡进入列表", page.url.endswith("#library"))
        rows = page.locator("tbody tr.clickable").count()
        check("完结筛选后 7 条", rows == 7, f"实际 {rows}")
        check("状态筛选下拉=完结",
              page.locator('[data-action="filter"][data-key="status"]').input_value() == "completed")

        # 11. 搜索过滤
        page.locator('[data-action="query"]').fill("科幻")
        page.wait_for_timeout(150)
        rows = page.locator("tbody tr.clickable").count()
        check("搜索“科幻”命中", rows >= 3, f"实际 {rows}")

        # 12. 清空搜索，按作者排序
        page.locator('[data-action="query"]').fill("")
        page.wait_for_timeout(150)
        page.locator('th[data-action="sort"][data-sort="author"]').first.click()
        page.wait_for_timeout(150)
        first = page.locator("tbody tr.clickable td:nth-child(2)").first.inner_text()
        check("按作者排序首行", first in ("林澈", "苏晚", "赵砚", "陈糯", "顾一"), first)

        # 13. 翻页（重置为全部 18 条，共 3 页）
        page.locator('[data-action="filter"][data-key="status"]').select_option("all")
        page.wait_for_timeout(150)
        page.locator('[data-action="page"][data-dir="1"]').click()
        page.wait_for_timeout(150)
        check("翻到第 2 页", "2 /" in page.locator(".pager").inner_text())
        page.locator('[data-action="page"][data-dir="-1"]').click()
        page.wait_for_timeout(150)

        # 14. 点行进详情
        page.locator("tbody tr.clickable").first.click()
        page.wait_for_timeout(200)
        check("进入详情页", "#detail:" in page.url)
        title = page.locator(".page-head h2").inner_text()
        check("详情标题非空", bool(title), title)
        page.locator('[data-action="back-library"]').click()
        page.wait_for_timeout(150)

        # 15. 任务 / 云端 / 安全 / 主题 / 设置 导航可达
        for route in ["tasks", "cloud", "security", "themes", "settings"]:
            page.locator(f'[data-action="nav"][data-route="{route}"]').first.click()
            page.wait_for_timeout(120)
            check(f"导航可达 {route}", page.url.endswith("#" + route))

        # 16. 主题切换：深色主题即时生效
        page.locator('[data-action="nav"][data-route="themes"]').first.click()
        page.wait_for_timeout(120)
        before = page.evaluate("getComputedStyle(document.body).backgroundColor")
        page.locator('[data-action="pick-theme"].btn[data-id="dark"]').click()
        page.wait_for_timeout(150)
        after = page.evaluate("getComputedStyle(document.body).backgroundColor")
        check("深色主题背景变化", before != after, f"{before} → {after}")

        # 17. 打开编辑器弹窗，改强调色并保存
        page.locator('[data-action="edit-theme"][data-id="dark"]').click()
        page.wait_for_timeout(150)
        check("编辑器弹窗打开", page.locator(".modal").count() == 1)
        page.locator('[data-action="editor-color"][data-key="primary"]').fill("#8844ff")
        page.wait_for_timeout(120)
        primary = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--primary')")
        check("编辑器颜色即时预览", "#8844ff" in primary, primary.strip())
        page.locator('[data-action="save-theme"]').click()
        page.wait_for_timeout(200)
        check("弹窗关闭", page.locator(".modal").count() == 0)

        # 18. 布局 B / C 切换
        page.locator('[data-action="nav"][data-route="settings"]').first.click()
        page.wait_for_timeout(120)
        page.locator('input[name="layout"][value="topbar"]').check()
        page.wait_for_timeout(150)
        check("布局 B 顶栏显示", page.locator(".layout-topbar .topbar").count() == 1)
        page.locator('input[name="layout"][value="sidebar-toolbar"]').check()
        page.wait_for_timeout(150)
        check("布局 C 侧栏+工具栏", page.locator(".layout-sidebar-toolbar .topbar").count() == 1)

        # 19. 家庭 / 办公模式切换
        page.locator('[data-action="mode"][data-mode="family"]').click()
        page.wait_for_timeout(120)
        check("家庭模式切换", page.evaluate("document.body.dataset.mode") == "family")
        check("模式按钮高亮", page.locator('[data-action="mode"][data-mode="family"]').evaluate(
            "el => el.classList.contains('primary')"))

        # 20. 演示操作 toast 不宣称真实成功
        page.locator('[data-action="nav"][data-route="cloud"]').first.click()
        page.wait_for_timeout(120)
        page.locator('[data-action="demo"][data-what="云端同步"]').first.click()
        page.wait_for_timeout(120)
        toast = page.locator(".toast").last.inner_text()
        check("演示 toast 标注未执行真实操作", "未执行真实操作" in toast, toast)

        browser.close()

    real_errors = [e for e in errors if not any(
        x in e.lower() for x in ("dbus", "shared_memory", "404", "favicon"))]
    check("无页面 JS 报错", len(real_errors) == 0, "; ".join(real_errors[:3]))

    if failures:
        print("\n失败用例：" + "; ".join(failures))
        sys.exit(1)
    print("\n全部自测通过（演示数据，未连接真实后端 / 云盘）。")


if __name__ == "__main__":
    main()
