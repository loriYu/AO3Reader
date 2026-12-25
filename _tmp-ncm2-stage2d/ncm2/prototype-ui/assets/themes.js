/*
 * NCM 2.0 UI 原型 · 主题系统（方案 C）。
 * - 官方主题多套；可调整背景 / 文字 / 按钮 / 边框 / 强调色；
 * - 可复制已有主题并修改，保存自定义主题（localStorage，仅本演示本地留存）；
 * - 主题由用户手动选择，不按时间 / 地点自动切换；
 * - 家庭 / 办公模式与视觉主题解耦，独立记忆。
 */
(function (global) {
  "use strict";

  // 主题配色字段（映射到 CSS 变量）。
  const OFFICIAL_THEMES = [
    {
      id: "office",
      name: "办公 · 明亮",
      desc: "清爽明亮，适合白天长时间阅读与整理。",
      palette: {
        bg: "#f4f6f8", panel: "#ffffff", nav: "#ffffff", toolbar: "#eef1f5",
        text: "#1f2733", muted: "#6b7686", border: "#dbe1e8",
        primary: "#2f6fed", primaryText: "#ffffff", rowAlt: "#f7f9fc",
      },
    },
    {
      id: "home",
      name: "家庭 · 温暖",
      desc: "温暖柔和的米色基调，偏放松的夜间氛围。",
      palette: {
        bg: "#f6efe6", panel: "#fffaf3", nav: "#fbf3e8", toolbar: "#f1e6d6",
        text: "#3a2f26", muted: "#8a7866", border: "#e6d7c3",
        primary: "#c8743a", primaryText: "#ffffff", rowAlt: "#fbf3ea",
      },
    },
    {
      id: "dark",
      name: "深色",
      desc: "低亮度深色背景，减少夜间刺眼感。",
      palette: {
        bg: "#161a21", panel: "#20262f", nav: "#1b2028", toolbar: "#262d38",
        text: "#e6eaf0", muted: "#93a0b0", border: "#333c49",
        primary: "#6c8ef0", primaryText: "#10141a", rowAlt: "#1c222b",
      },
    },
  ];

  const CUSTOM_KEY = "ncm2_proto.customThemes";

  function loadCustom() {
    try {
      return JSON.parse(localStorage.getItem(CUSTOM_KEY) || "[]");
    } catch (e) {
      return [];
    }
  }

  function saveCustom(list) {
    localStorage.setItem(CUSTOM_KEY, JSON.stringify(list));
  }

  function findTheme(id) {
    return OFFICIAL_THEMES.find((t) => t.id === id) ||
      loadCustom().find((t) => t.id === id) || null;
  }

  function addCustomTheme(theme) {
    const list = loadCustom();
    const idx = list.findIndex((t) => t.id === theme.id);
    if (idx >= 0) list[idx] = theme; else list.push(theme);
    saveCustom(list);
  }

  function removeCustomTheme(id) {
    saveCustom(loadCustom().filter((t) => t.id !== id));
  }

  global.NCM_THEMES = {
    OFFICIAL_THEMES,
    loadCustom,
    saveCustom,
    findTheme,
    addCustomTheme,
    removeCustomTheme,
  };
})(window);
