/*
 * NCM 2.0 UI 原型 · 演示数据（纯前端内嵌，不读正式书库、不连云端）。
 * 字段口径仅用于界面展示，不代表真实业务数据。
 */
(function (global) {
  "use strict";

  // 状态枚举（与现有业务口径保持展示层一致，只读）：
  // 完结状态 status: completed 完结 / ongoing 未完结 / unknown 未知
  // 归档 archived: yes 已归档 / no 未归档
  // 云端 cloud: yes 已备 / partial 部分 / none 未备
  const BOOKS = [
    { id: "b01", title: "长夜余烬", author: "林澈", status: "completed", archived: "yes", cloud: "yes",
      tags: ["科幻", "连载完结"], intro: "近未来架空背景下的群像叙事，围绕一座能源枯竭后的城市展开。",
      updatedAt: "2026-12-20 21:14", source: "聚合书源", sizeMB: 4.2, progress: 62, chapters: 187 },
    { id: "b02", title: "山风记", author: "苏晚", status: "ongoing", archived: "no", cloud: "partial",
      tags: ["古风", "山水"], intro: "山居少年下山游历的成长故事，节奏舒缓，风物描写见长。",
      updatedAt: "2026-12-24 08:52", source: "聚合书源", sizeMB: 2.8, progress: 18, chapters: 96 },
    { id: "b03", title: "雾中站台", author: "赵砚", status: "unknown", archived: "no", cloud: "none",
      tags: ["悬疑"], intro: "", updatedAt: "2026-12-11 19:03", source: "手动导入", sizeMB: 1.1,
      progress: 0, chapters: 22 },
    { id: "b04", title: "星落十二行", author: "林澈", status: "completed", archived: "yes", cloud: "yes",
      tags: ["科幻", "星际"], intro: "十二行星航线之间的通讯与商贸故事，硬科幻设定。",
      updatedAt: "2026-11-30 12:40", source: "聚合书源", sizeMB: 6.7, progress: 100, chapters: 240 },
    { id: "b05", title: "面包与潮汐", author: "陈糯", status: "ongoing", archived: "no", cloud: "none",
      tags: ["日常", "治愈"], intro: "临海小镇面包店的日常，穿插潮汐与季节变化。",
      updatedAt: "2026-12-23 22:17", source: "聚合书源", sizeMB: 1.9, progress: 45, chapters: 58 },
    { id: "b06", title: "旧城档案", author: "赵砚", status: "completed", archived: "no", cloud: "partial",
      tags: ["悬疑", "纪实"], intro: "旧城区拆迁档案里翻出的陈年旧案，双线推进。",
      updatedAt: "2026-12-05 16:28", source: "手动导入", sizeMB: 3.3, progress: 80, chapters: 131 },
    { id: "b07", title: "白噪音练习册", author: "顾一", status: "ongoing", archived: "yes", cloud: "yes",
      tags: ["都市", "心理"], intro: "城市青年的情绪与职场观察，短篇连作。",
      updatedAt: "2026-12-22 10:11", source: "聚合书源", sizeMB: 2.2, progress: 33, chapters: 74 },
    { id: "b08", title: "渡河人", author: "苏晚", status: "unknown", archived: "no", cloud: "none",
      tags: ["古风"], intro: "", updatedAt: "2026-10-28 07:55", source: "聚合书源", sizeMB: 0.9,
      progress: 0, chapters: 15 },
    { id: "b09", title: "黄铜时钟", author: "顾一", status: "completed", archived: "yes", cloud: "yes",
      tags: ["科幻", "时间"], intro: "一台能回溯一小时的黄铜时钟带来的连锁反应。",
      updatedAt: "2026-12-18 23:41", source: "聚合书源", sizeMB: 5.0, progress: 100, chapters: 203 },
    { id: "b10", title: "野渡无人", author: "陈糯", status: "ongoing", archived: "no", cloud: "partial",
      tags: ["山水", "日常"], intro: "渡口摆渡人的四季见闻，章节短而独立。",
      updatedAt: "2026-12-24 07:20", source: "聚合书源", sizeMB: 1.5, progress: 27, chapters: 41 },
    { id: "b11", title: "晚安便利店", author: "赵砚", status: "completed", archived: "no", cloud: "none",
      tags: ["都市"], intro: "夜班便利店遇见的各色客人，每个顾客一个故事。",
      updatedAt: "2026-11-19 21:09", source: "手动导入", sizeMB: 2.6, progress: 91, chapters: 118 },
    { id: "b12", title: "赤道雨带", author: "林澈", status: "unknown", archived: "yes", cloud: "yes",
      tags: ["科幻", "冒险"], intro: "赤道气象考察队在暴雨带中失联后的救援线。",
      updatedAt: "2026-12-02 14:36", source: "聚合书源", sizeMB: 3.9, progress: 12, chapters: 66 },
    { id: "b13", title: "纸鸢与风", author: "苏晚", status: "ongoing", archived: "no", cloud: "none",
      tags: ["古风", "日常"], intro: "春日纸鸢引出的旧友重逢，言情向轻量叙事。",
      updatedAt: "2026-12-21 19:58", source: "聚合书源", sizeMB: 1.3, progress: 54, chapters: 37 },
    { id: "b14", title: "深井回声", author: "顾一", status: "completed", archived: "yes", cloud: "partial",
      tags: ["悬疑", "心理"], intro: "老宅深井里的回声与童年记忆交织，心理悬疑。",
      updatedAt: "2026-12-09 11:47", source: "手动导入", sizeMB: 4.4, progress: 100, chapters: 152 },
    { id: "b15", title: "柑橘地图", author: "陈糯", status: "ongoing", archived: "no", cloud: "yes",
      tags: ["治愈", "日常"], intro: "沿着柑橘产地铺开的旅行随笔式连载。",
      updatedAt: "2026-12-23 18:02", source: "聚合书源", sizeMB: 1.7, progress: 39, chapters: 49 },
    { id: "b16", title: "第四面墙之后", author: "林澈", status: "unknown", archived: "no", cloud: "none",
      tags: ["科幻", "meta"], intro: "", updatedAt: "2026-09-30 20:25", source: "聚合书源", sizeMB: 2.0,
      progress: 0, chapters: 28 },
    { id: "b17", title: "山脊线", author: "赵砚", status: "completed", archived: "no", cloud: "partial",
      tags: ["冒险", "纪实"], intro: "徒步穿越多条山脊线的纪实记录，附路线与海拔。",
      updatedAt: "2026-12-15 09:13", source: "手动导入", sizeMB: 3.1, progress: 76, chapters: 88 },
    { id: "b18", title: "微光信号", author: "顾一", status: "ongoing", archived: "yes", cloud: "none",
      tags: ["都市", "职场"], intro: "通讯行业新人在项目与人际之间寻找微光信号。",
      updatedAt: "2026-12-20 22:44", source: "聚合书源", sizeMB: 2.4, progress: 61, chapters: 72 },
  ];

  const TASKS = [
    { id: "t01", title: "下载《山风记》最新章节", type: "下载", status: "running", progress: 64,
      message: "正在抓取第 97–100 章", updatedAt: "2026-12-25 10:12" },
    { id: "t02", title: "归档《星落十二行》副本", type: "归档", status: "done", progress: 100,
      message: "已写入归档包，校验通过", updatedAt: "2026-12-25 09:48" },
    { id: "t03", title: "云端同步《白噪音练习册》", type: "同步", status: "done", progress: 100,
      message: "增量 3 条已备份至缤纷云", updatedAt: "2026-12-25 09:31" },
    { id: "t04", title: "校验《旧城档案》完整性", type: "校验", status: "failed", progress: 41,
      message: "第 118 章解析失败，已挂起待人工复核", updatedAt: "2026-12-25 08:57" },
    { id: "t05", title: "下载《野渡无人》", type: "下载", status: "queued", progress: 0,
      message: "排队中，等待下载槽位", updatedAt: "2026-12-25 08:40" },
    { id: "t06", title: "归档《黄铜时钟》副本", type: "归档", status: "done", progress: 100,
      message: "已写入归档包，校验通过", updatedAt: "2026-12-24 22:15" },
    { id: "t07", title: "云端同步《柑橘地图》", type: "同步", status: "running", progress: 22,
      message: "正在上传新增章节", updatedAt: "2026-12-25 10:15" },
    { id: "t08", title: "校验《渡河人》目录", type: "校验", status: "failed", progress: 10,
      message: "章节序号断档，缺少第 9 章", updatedAt: "2026-12-24 20:03" },
  ];

  const CLOUD = [
    { key: "lan", name: "小蓝云盘", provider: "过渡盘", status: "online", files: 126,
      usedMB: 382, totalMB: 2048, note: "未完结 / 完结未知作品过渡存放（演示状态，非真实连接）" },
    { key: "bin", name: "缤纷云 S3", provider: "终稿主盘", status: "online", files: 58,
      usedMB: 614, totalMB: 4096, note: "已完结正本终稿存放（演示状态，非真实连接）" },
  ];

  const AUDIT = [
    { id: "a01", time: "2026-12-25 10:12", action: "下载意图登记", source: "聚合书源", category: "下载",
      result: "已登记", medium: "库", detail: "《山风记》章节抓取" },
    { id: "a02", time: "2026-12-25 09:48", action: "归档意图登记", source: "本地归档", category: "归档",
      result: "已登记", medium: "库", detail: "《星落十二行》副本" },
    { id: "a03", time: "2026-12-25 09:31", action: "同步意图登记", source: "云端适配", category: "同步",
      result: "已登记", medium: "库", detail: "《白噪音练习册》增量备份" },
    { id: "a04", time: "2026-12-25 08:57", action: "校验失败挂起", source: "本地校验", category: "校验",
      result: "阻断待复核", medium: "库", detail: "《旧城档案》第 118 章解析失败" },
    { id: "a05", time: "2026-12-24 22:15", action: "归档意图登记", source: "本地归档", category: "归档",
      result: "已登记", medium: "库", detail: "《黄铜时钟》副本" },
    { id: "a06", time: "2026-12-24 20:03", action: "校验失败挂起", source: "本地校验", category: "校验",
      result: "阻断待复核", medium: "库", detail: "《渡河人》章节序号断档" },
    { id: "a07", time: "2026-12-24 18:20", action: "模式切换", source: "本地设置", category: "设置",
      result: "已记录", medium: "库", detail: "家庭 / 办公模式手动切换" },
  ];

  const ANOMALIES = [
    { id: "x01", time: "2026-12-25 08:57", severity: "中", kind: "解析失败",
      message: "《旧城档案》第 118 章解析失败，任务已挂起，等待人工复核。" },
    { id: "x02", time: "2026-12-24 20:03", severity: "低", kind: "目录断档",
      message: "《渡河人》章节序号断档，缺少第 9 章，已标记待核对。" },
    { id: "x03", time: "2026-12-24 16:40", severity: "低", kind: "来源异常",
      message: "某聚合书源短时限流，已自动退避，未发起重复抓取。" },
  ];

  // 授权（演示展示，不连接真实权限系统）
  const GRANTS = [
    { id: "g01", object: "下载任务", scope: "本地书库内", source: "聚合书源", granted: true, expire: "本次会话" },
    { id: "g02", object: "归档副本写入", scope: "本地归档目录", source: "本地归档", granted: true, expire: "长期" },
    { id: "g03", object: "云端备份", scope: "演示盘", source: "云端适配", granted: false, expire: "未授权" },
  ];

  global.NCM_DEMO = { BOOKS, TASKS, CLOUD, AUDIT, ANOMALIES, GRANTS };
})(window);
