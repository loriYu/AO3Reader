#!/usr/bin/env python3
"""NCM 2.0 UI 原型 · 无头交互自测（纯前端，不连后端 / 云盘）。

用 Playwright 驱动系统 Chromium，走查导航、统计入口、列表搜索 / 筛选 / 排序 /
分页、详情跳转、主题切换、布局切换、模式切换、主题编辑器弹窗。
仅操作内嵌演示数据；不触发任何真实上传 / 下载 / 删除 / 归档 / 同步。
"""
import sys
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765/index.html"
failures = []


def check(name, cond, detail=""):
    tag = "PASS" if cond else "FAIL"
    print(f"[{tag}] {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        failures.append(name)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path="/usr/local/bin/chromium",
                                    args=["--no-sandbox", "--disable-gpu"])
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))

        # 1. 首页：统计卡与导航
        page.goto(BASE + "#home")
        page.wait_for_timeout(300)
        check("首页统计卡 12 张", page.locator(".stat-card").count() == 12,
              f"实际 {page.locator('.stat-card').count()}")
        check("导航项 7 个", page.locator(".nav-item").count() == 7,
              f"实际 {page.locator('.nav-item').count()}")

        # 2. 点“完结”统计卡 → 带筛选进列表
        page.locator('[data-action="goto-library"]').first.click()
        page.wait_for_timeout(200)
        check("统计卡进入列表", page.url.endswith("#library"))
        rows = page.locator("tbody tr.clickable").count()
        check("完结筛选后 7 条", rows == 7, f"实际 {rows}")
        check("状态筛选下拉=完结",
              page.locator('[data-action="filter"][data-key="status"]').input_value() == "completed")

        # 3. 搜索过滤
        page.locator('[data-action="query"]').fill("科幻")
        page.wait_for_timeout(150)
        rows = page.locator("tbody tr.clickable").count()
        check("搜索“科幻”命中", rows >= 3, f"实际 {rows}")

        # 4. 清空搜索，按作者排序
        page.locator('[data-action="query"]').fill("")
        page.wait_for_timeout(150)
        page.locator('th[data-action="sort"][data-sort="author"]').first.click()
        page.wait_for_timeout(150)
        first = page.locator("tbody tr.clickable td:nth-child(2)").first.inner_text()
        check("按作者排序首行", first in ("林澈", "苏晚", "赵砚", "陈糯", "顾一"), first)

        # 5. 翻页（重置为全部 18 条，共 3 页）
        page.locator('[data-action="filter"][data-key="status"]').select_option("all")
        page.wait_for_timeout(150)
        page.locator('[data-action="page"][data-dir="1"]').click()
        page.wait_for_timeout(150)
        check("翻到第 2 页", "2 /" in page.locator(".pager").inner_text())
        page.locator('[data-action="page"][data-dir="-1"]').click()
        page.wait_for_timeout(150)

        # 6. 点行进详情
        page.locator("tbody tr.clickable").first.click()
        page.wait_for_timeout(200)
        check("进入详情页", "#detail:" in page.url)
        title = page.locator(".page-head h2").inner_text()
        check("详情标题非空", bool(title), title)
        page.locator('[data-action="back-library"]').click()
        page.wait_for_timeout(150)

        # 7. 任务 / 云端 / 安全 / 主题 / 设置 导航可达
        for route in ["tasks", "cloud", "security", "themes", "settings"]:
            page.locator(f'[data-action="nav"][data-route="{route}"]').first.click()
            page.wait_for_timeout(120)
            check(f"导航可达 {route}", page.url.endswith("#" + route))

        # 8. 主题切换：深色主题即时生效
        page.locator('[data-action="nav"][data-route="themes"]').first.click()
        page.wait_for_timeout(120)
        before = page.evaluate("getComputedStyle(document.body).backgroundColor")
        page.locator('[data-action="pick-theme"].btn[data-id="dark"]').click()
        page.wait_for_timeout(150)
        after = page.evaluate("getComputedStyle(document.body).backgroundColor")
        check("深色主题背景变化", before != after, f"{before} → {after}")

        # 9. 打开编辑器弹窗，改强调色并保存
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

        # 10. 布局 B / C 切换
        page.locator('[data-action="nav"][data-route="settings"]').first.click()
        page.wait_for_timeout(120)
        page.locator('input[name="layout"][value="topbar"]').check()
        page.wait_for_timeout(150)
        check("布局 B 顶栏显示", page.locator(".layout-topbar .topbar").count() == 1)
        page.locator('input[name="layout"][value="sidebar-toolbar"]').check()
        page.wait_for_timeout(150)
        check("布局 C 侧栏+工具栏", page.locator(".layout-sidebar-toolbar .topbar").count() == 1)

        # 11. 家庭 / 办公模式切换
        page.locator('[data-action="mode"][data-mode="family"]').click()
        page.wait_for_timeout(120)
        check("家庭模式切换", page.evaluate("document.body.dataset.mode") == "family")
        check("模式按钮高亮", page.locator('[data-action="mode"][data-mode="family"]').evaluate(
            "el => el.classList.contains('primary')"))

        # 12. 演示操作 toast 不宣称真实成功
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
