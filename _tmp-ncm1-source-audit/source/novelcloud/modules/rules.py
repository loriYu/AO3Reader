"""正则规则 + 版本标记词库。

规则保存在 数据目录/Database/rules.json，可以导入导出、启停、调优先级。
启用前做 ReDoS 风险检查：拒绝嵌套量词、超长模式，并在有限长度文本上执行。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

DEFAULT_LEXICON = {
    "version": [
        "精校版", "精校", "修订版", "校对版", "典藏版", "珍藏版", "完整版", "全集", "合集",
        "未删减", "完整精校", "精排", "精排版", "番外全", "V2", "V3", "V4",
    ],
    "status": ["完结", "已完结", "全本", "完本", "连载中", "连载", "未完结", "太监", "TJ"],
    "quality": ["无广告", "去水印", "无弹窗", "纯净版", "无水印", "无乱码"],
}

DEFAULT_RULES = [
    {
        "id": "r_site_suffix",
        "name": "去掉网址后缀",
        "target": "filename",
        "pattern": r"(?:www\.)?[A-Za-z0-9\-]+\.(?:com|net|org|cn|cc|xyz|top|info|me|la)",
        "replacement": "",
        "enabled": True,
        "priority": 10,
    },
    {
        "id": "r_site_bracket",
        "name": "去掉【某某小说网】类站点标签",
        "target": "filename",
        "pattern": r"【[^】]{0,12}(?:网|书屋|书城|论坛|社区|首发|下载)】",
        "replacement": "",
        "enabled": True,
        "priority": 20,
    },
    {
        "id": "r_pipe_category_prefix",
        "name": "去掉丨分类丨 / |分类| 前缀",
        "target": "filename",
        # 网盘/论坛导出的书名常带一段分类前缀：`丨近代现代丨《默脉》作者∶木更木更`
        # `|BL同人 | 《大宋第一衙内》作者：素衣渡江`
        # 竖线有三种常见写法：`丨`（U+4E38，中文竖笔）、`|`（半角）、`｜`（全角）。
        # 只剥开头这一段分类，不动后面的书名和「作者：」，作者仍交给识别器解析。
        "pattern": r"^\s*[丨|｜]\s*[^丨|｜]{1,40}?\s*[丨|｜]\s*",
        "replacement": "",
        "enabled": True,
        "priority": 15,
    },
    {
        "id": "r_favorites_prefix",
        "name": "去掉「1.1万收藏」/「1.1万收藏 +」前缀",
        "target": "filename",
        # 网盘包名/文件名常见的收藏数前缀：`1.1万收藏背刺主角后`、
        # `1.2万收藏 + 在全球选秀当顶流`、`3000收藏 书名`。
        # 只剥开头这一段，后面的书名原样保留。
        "pattern": r"^\s*\d+(?:\.\d+)?\s*(?:万|千|百)?\s*收藏\s*(?:\+|＋)?\s*[-—–·:：、]?\s*",
        "replacement": "",
        "enabled": True,
        "priority": 12,
    },
    {
        "id": "r_genre_bracket_head",
        "name": "去掉书名开头的题材标签（【快穿】/〔快穿〕等）",
        "target": "filename",
        # 只剥「整个方括号就是题材词」的情况，不当成通用去括号：
        # `【快穿】攻略对象都是深井冰` 要清洗；`【综英美】蝙蝠搭档` 这类同人前缀不硬删。
        "pattern": (
            r"^\s*[【\[［〖〔]\s*(?:快穿|穿书|娱乐圈|向哨|哨向|无限流|重生|穿越|系统|末世|星际|"
            r"ABO|全息|机甲|修仙|仙侠|玄幻|武侠|校园|电竞|直播|种田文?|豪门|宫廷|宫斗|"
            r"悬疑|刑侦|甜宠|爽文|虐文|万人迷|无CP|双性|生子|女尊|兽人|异能|位面|网游|"
            r"竞技|职场|短篇|团宠)\s*[】\]］〗〕]\s*"
        ),
        "replacement": "",
        "enabled": True,
        "priority": 11,
    },
    {
        "id": "r_genre_bracket_tail",
        "name": "去掉书名结尾的题材标签（【快穿】/〔快穿〕等）",
        "target": "filename",
        # 对应结尾写法：`和主神结仇后【快穿】`、`恋爱游戏【娱乐圈】`。
        "pattern": (
            r"\s*[【\[［〖〔]\s*(?:快穿|穿书|娱乐圈|向哨|哨向|无限流|重生|穿越|系统|末世|星际|"
            r"ABO|全息|机甲|修仙|仙侠|玄幻|武侠|校园|电竞|直播|种田文?|豪门|宫廷|宫斗|"
            r"悬疑|刑侦|甜宠|爽文|虐文|万人迷|无CP|双性|生子|女尊|兽人|异能|位面|网游|"
            r"竞技|职场|短篇|团宠)\s*[】\]］〗〕]\s*$"
        ),
        "replacement": "",
        "enabled": True,
        "priority": 11,
    },
    {
        "id": "r_chapter_space",
        "name": "章节号规范（全角数字→半角）",
        "target": "chapter",
        "pattern": r"^(第)\s*([０-９]{1,6})\s*([章节回])",
        "replacement": r"\1\2\3",
        "enabled": True,
        "priority": 30,
    },
]

RISK_PATTERNS = [
    re.compile(r"\((?:[^()]*[+*][^()]*)\)[+*{]"),                      # (a+)+ / (a*)*
    re.compile(r"\((?:[^()]*\|[^()]*)\)[+*{]"),                        # (a|b)+ 分支内又量词
    re.compile(r"(?:\.\*){2,}"),                                        # .*.*
    re.compile(r"(?:\[[^\]]+\][+*]){2,}"),                              # [a-z]+[0-9]+...
]
# 默认规则升级标记：老用户的 rules.json 里只有 r_site_* 那几条，
# 升级后要补上新增的默认规则，但不能每次启动都把用户删掉的规则又塞回来。
DEFAULTS_REVISION = 4


def check_pattern(pattern: str) -> tuple[bool, str]:
    if not pattern:
        return False, "正则不能为空"
    if len(pattern) > 300:
        return False, "正则过长（超过 300 字符）"
    try:
        re.compile(pattern)
    except re.error as exc:
        return False, f"正则语法错误：{exc}"
    for risk in RISK_PATTERNS:
        if risk.search(pattern):
            return False, "正则存在灾难性回溯风险（嵌套量词），已拒绝"
    return True, ""


class RuleStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.lexicon: dict[str, list[str]] = {k: list(v) for k, v in DEFAULT_LEXICON.items()}
        self.rules: list[dict] = [dict(r) for r in DEFAULT_RULES]
        self.ad_keywords: list[str] = []
        self.defaults_revision = DEFAULTS_REVISION
        self.on_changed = None  # 规则一变就回调（手机脚本自动重新生成挂在 app.py 上）
        self.load()

    # ---------- 持久化 ----------
    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return
        lexicon = data.get("lexicon") or {}
        for key, values in lexicon.items():
            if isinstance(values, list):
                self.lexicon[key] = [str(v) for v in values]
        if isinstance(data.get("rules"), list):
            self.rules = data["rules"]
        if isinstance(data.get("ad_keywords"), list):
            self.ad_keywords = [str(v).strip() for v in data["ad_keywords"] if str(v).strip()]
        try:
            self.defaults_revision = int(data.get("defaults_revision") or 1)
        except (TypeError, ValueError):
            self.defaults_revision = 1
        self._migrate_defaults()

    def _migrate_defaults(self) -> None:
        """老 rules.json 里没有新增的默认规则时补一次；升级标记之后不再反复补。"""
        if self.defaults_revision >= DEFAULTS_REVISION:
            return
        known = {str(rule.get("id") or "") for rule in self.rules}
        changed = False
        for default in DEFAULT_RULES:
            if default["id"] not in known:
                self.rules.append(dict(default))
                changed = True
        self.defaults_revision = DEFAULTS_REVISION
        if changed:
            # 落盘，否则下次启动又从旧 revision 重补一遍（界面上看不出，但会反复迁移）。
            try:
                self.save()
            except Exception:  # noqa: BLE001
                pass

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "lexicon": self.lexicon,
            "rules": self.rules,
            "ad_keywords": self.ad_keywords,
            "defaults_revision": self.defaults_revision,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
        self._notify()

    def _notify(self) -> None:
        """规则变了 → 通知外部（把手机端 Scriptable 脚本重新生成一份）。"""
        hook = getattr(self, "on_changed", None)
        if hook is None:
            return
        try:
            hook()
        except Exception:  # noqa: BLE001
            pass

    # ---------- 词库 ----------
    def all_tags(self) -> list[str]:
        tags: list[str] = []
        for values in self.lexicon.values():
            tags.extend(values)
        return sorted(set(tags), key=len, reverse=True)

    def add_tag(self, category: str, tag: str) -> bool:
        tag = tag.strip()
        if not tag:
            return False
        self.lexicon.setdefault(category, [])
        if tag in self.lexicon[category]:
            return False
        self.lexicon[category].append(tag)
        self.save()
        return True

    def remove_tag(self, category: str, tag: str) -> bool:
        values = self.lexicon.get(category, [])
        if tag in values:
            values.remove(tag)
            self.save()
            return True
        return False

    # ---------- 手工广告词表（纯关键词兜底） ----------
    def add_ad_keyword(self, word: str) -> bool:
        word = word.strip()
        if not word:
            return False
        if any(word.lower() == w.lower() for w in self.ad_keywords):
            return False
        self.ad_keywords.append(word)
        self.save()
        return True

    def remove_ad_keyword(self, word: str) -> bool:
        for index, existing in enumerate(self.ad_keywords):
            if existing.lower() == word.lower():
                self.ad_keywords.pop(index)
                self.save()
                return True
        return False

    def classify(self, token: str) -> str | None:
        """把括号里的词归类为 version / status / quality。"""
        token = token.strip()
        for category, values in self.lexicon.items():
            for value in values:
                if value and value.lower() in token.lower():
                    return category
        return None

    # ---------- 规则 ----------
    def chapter_title_patterns(self) -> list[str]:
        """用户自定义的整行章节标题正则（target=chapter_title），供 TXT 解析合并内置规则。
        只取显式 chapter_title 规则，all/filename/ad 等替换型规则不参与标题匹配。"""
        return [
            str(r.get("pattern", ""))
            for r in self.rules
            if r.get("enabled", True) and r.get("target") == "chapter_title"
            and str(r.get("pattern", "")).strip()
        ]

    def enabled_rules(self, target: str | None = None) -> list[dict]:
        rules = [r for r in self.rules if r.get("enabled", True)]
        if target:
            rules = [r for r in rules if r.get("target") in (target, "all", None)]
        return sorted(rules, key=lambda r: (r.get("priority", 100), r.get("id", "")))

    def apply(self, text: str, target: str = "filename", max_len: int = 20000) -> str:
        if not text:
            return text
        sample = text[:max_len]
        for rule in self.enabled_rules(target):
            ok, _ = check_pattern(rule.get("pattern", ""))
            if not ok:
                continue
            try:
                sample = re.sub(rule["pattern"], rule.get("replacement", ""), sample)
            except re.error:
                continue
        return sample + text[max_len:]

    def upsert_rule(self, rule: dict) -> tuple[bool, str]:
        ok, msg = check_pattern(rule.get("pattern", ""))
        if not ok:
            return False, msg
        rule.setdefault("target", "filename")
        rule.setdefault("replacement", "")
        rule.setdefault("enabled", True)
        rule.setdefault("priority", 100)
        rule.setdefault("id", f"r_{len(self.rules) + 1}")
        for index, existing in enumerate(self.rules):
            if existing.get("id") == rule["id"]:
                self.rules[index] = rule
                self.save()
                return True, "已更新"
        self.rules.append(rule)
        self.save()
        return True, "已新增"

    def delete_rule(self, rule_id: str) -> bool:
        for index, rule in enumerate(self.rules):
            if rule.get("id") == rule_id:
                self.rules.pop(index)
                self.save()
                return True
        return False

    def export(self, path: str | Path) -> None:
        Path(path).write_text(
            json.dumps(
                {"lexicon": self.lexicon, "rules": self.rules,
                 "ad_keywords": self.ad_keywords,
                 "defaults_revision": self.defaults_revision},
                ensure_ascii=False, indent=2,
            ),
            encoding="utf-8",
        )

    def import_from(self, path: str | Path) -> tuple[bool, str]:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            return False, f"读取失败：{exc}"
        for key, values in (data.get("lexicon") or {}).items():
            if isinstance(values, list):
                self.lexicon[key] = [str(v) for v in values]
        for rule in data.get("rules") or []:
            ok, _ = check_pattern(rule.get("pattern", ""))
            if ok:
                self.rules.append(rule)
        if isinstance(data.get("ad_keywords"), list):
            for word in data["ad_keywords"]:
                word = str(word).strip()
                if word and word.lower() not in (w.lower() for w in self.ad_keywords):
                    self.ad_keywords.append(word)
        self.save()
        return True, "导入完成"
