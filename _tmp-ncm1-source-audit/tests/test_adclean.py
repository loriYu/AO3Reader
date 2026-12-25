"""书头/简介去广告。"""
from __future__ import annotations

from novelcloud.modules.adclean import (
    clean_body,
    clean_head,
    clean_summary,
    HOMOPHONE_AD,
    SIGN_OFF,
    DEFAULT_DROP_RULES,
    is_ad_line,
    is_body_ad_line,
    strip_ad_spans,
)
from novelcloud.modules.tagging import summary_of


def test_is_ad_line_recognises_head_ads():
    assert is_ad_line("此文件由小说互动共享平台书友上传")
    assert is_ad_line("网址：www.aishu999.com")
    assert is_ad_line("来源： http://www.xhytd.com/136/")
    assert is_ad_line("天才一秒记住本站地址：[黄易天地]")
    assert is_ad_line("--------------------------------")
    assert not is_ad_line("他推开门，外面下着雨。")


def test_is_ad_line_recognises_wechat_weibo_block():
    """微博/种草、加 v 信进群、优惠券淘宝、.cn 域名、招揽话术，书头书尾都要认成广告。"""
    block = (
        "☆﹀╮=========================\n"
        " ╲╱更多好看小说资源分享与影视尽在微博 种草小呆萌\n"
        "看小说加v信dm4567d进群.加过呆萌的不要再加\n"
        "优惠券网站 http://c1ns.cn/dm 淘宝天猫优惠券都有\n"
        "欢迎各位小伙伴进来一看~~小二等着你们的到来呦！\n"
        "附：【本作品来自互联网,本人不做任何负责】内容版权归作者所有"
    )
    for ln in block.split("\n"):
        assert is_ad_line(ln), f"没认出广告行：{ln!r}"
    assert clean_head(block).strip() == ""


def test_clean_head_drops_leading_ads_only():
    head = (
        "此文件由小说互动共享平台书友上传\r\n"
        "网址：www.aishu999.com\r\n\r\n"
        "我骑扫帚去修仙\r\n"
        "混血巫师一朝穿越修仙界\r\n"
    )
    cleaned = clean_head(head)
    assert "aishu" not in cleaned
    assert "此文件由" not in cleaned
    assert "我骑扫帚去修仙" in cleaned


def test_clean_head_keeps_long_story_line_with_junk_word():
    story = "她默默整理好行李，推门走了出去，没有回头看一眼。" * 2
    cleaned = clean_head(story + "\n" + "www.x.com")
    assert cleaned.startswith("她默默整理好行李")


def test_strip_ad_spans_removes_inline_urls():
    text = "书名 正文开头 网址：www.abc.com 继续正文"
    out = strip_ad_spans(text)
    assert "www.abc.com" not in out
    assert "正文开头" in out and "继续正文" in out


def test_clean_summary_drops_ad_sentences():
    summary = (
        "一个关于复仇的故事。"
        "欢迎加入轻舞飞扬资源一群：192605260，每日同步追更。"
        "主角最终选择了离开。"
    )
    cleaned, changed = clean_summary(summary)
    assert changed
    assert "192605260" not in cleaned
    assert "复仇" in cleaned and "离开" in cleaned


def test_clean_summary_all_ads_returns_empty_for_reextract():
    cleaned, changed = clean_summary("本书由某某整理，版权归作者所有。请勿搬运。")
    assert changed
    assert cleaned == ""


def test_clean_summary_keeps_clean_text_untouched():
    text = "他推开门，雨下得很大。她没有回头。"
    cleaned, changed = clean_summary(text)
    assert not changed
    assert cleaned == text


def test_summary_of_strips_head_ads():
    head = "此文件由书友上传 网址：www.aishu999.com\n" + "文案：一个关于复仇的故事。主角最终离开。"
    summary = summary_of(head)
    assert "aishu" not in summary and "此文件由" not in summary
    assert "复仇" in summary


def test_clean_summary_strips_jjwxc_meta_block():
    """晋江文头那一串「分类+书名+作者+VIP+收藏/积分」不能当简介。"""
    summary = (
        "[ＢＬ同人] 《（足球同人）[足球]爱吃麻辣生存指南》作者：绝世嬷童降临此世【完结】 "
        "晋江VIP2026-01-27完结 总书评数：4654 当前被收藏数：3532 营养液数：18083 "
        "文章积分：76,940,968 本书简介：他拎着球鞋走进更衣室，谁也没抬头。"
    )
    cleaned, changed = clean_summary(summary)
    assert changed
    assert cleaned.startswith("他拎着球鞋走进更衣室")
    for junk in ("总书评数", "营养液", "晋江VIP", "本书简介", "作者："):
        assert junk not in cleaned


def test_clean_summary_strips_qidian_meta_block():
    summary = (
        "本书名称: 1992 矿场家属院 本书作者: 陶南烛 本书简介: 【正文完，修文中......】 "
        "矿场大院，陶家生了一对儿双胞胎，日子过得紧巴。"
    )
    cleaned, _ = clean_summary(summary)
    assert cleaned.startswith("矿场大院")
    for junk in ("本书名称", "本书作者", "正文完"):
        assert junk not in cleaned


def test_clean_summary_drops_resource_share_ad_line():
    summary = (
        "☆⌒===================∨更多好看小说资源分享与影视尽在微博 种草小呆萌 "
        "看小说加v信dm4567d进群.加过呆萌的不要再加 优惠券网站 淘宝天猫优惠券都有"
        "沈青梧穿成炮灰女配，只想种田养崽。"
    )
    cleaned, changed = clean_summary(summary)
    assert changed
    assert "优惠券" not in cleaned and "加v信" not in cleaned and "资源分享" not in cleaned
    assert "沈青梧" in cleaned


def test_clean_summary_strips_homophone_group_number():
    summary = (
        "她穿成书中女配，只想守着小院过日子。"
        "秋秋群一二三四五六七八九，进群交流剧情。"
        "后来她遇到了真正想共度一生的人。"
    )
    cleaned, changed = clean_summary(summary)
    assert changed
    assert "秋秋群" not in cleaned and "一二三四五六七八九" not in cleaned
    assert "穿成书中女配" in cleaned and "共度一生" in cleaned


def test_clean_summary_drops_homophone_only_sentence():
    cleaned, changed = clean_summary("球球群682154937，欢迎加群。")
    assert changed
    assert cleaned == ""


def test_clean_summary_strips_source_group_and_span():
    summary = (
        "本文取自腾讯群：七零9463七3零 群内H文更多更全 等你来吃肉~ 母神（虫族） "
        "【作品编号：237255】 连载中 投票 收藏到书柜 (314) "
        "原创 / 男男 / 未来 / 微H / 正剧 / 弱攻强受 / 美攻强受 "
        "我穿越到虫族，变成雄虫二十几年，依旧适应不了虫族的生活。"
    )
    cleaned, changed = clean_summary(summary)
    assert changed
    for junk in ("腾讯群", "群内H文", "等你来吃肉", "作品编号", "收藏到书柜",
                 "原创", "微H", "正剧", "弱攻强受"):
        assert junk not in cleaned, junk
    assert "我穿越到虫族" in cleaned


def test_clean_summary_strips_bare_circle_number():
    summary = "①3949463①或330①39493 光影（1V1）内容简介 亲近一点的人都知道，孟阳是个最最喜欢漂亮事物的人。"
    cleaned, changed = clean_summary(summary)
    assert changed
    assert "3949463" not in cleaned and "330" not in cleaned
    assert "孟阳" in cleaned


def test_clean_summary_strips_promo_clauses():
    summary = (
        "我本是杭州城内一个早已躺平的人类，直到那天白蛇来敲我家门。"
        "3、听说看过的人都被神仙庇佑好运连连了，来嘛反正也不花钱，戳进来看看……别逼我跪下来求你。"
    )
    cleaned, changed = clean_summary(summary)
    assert changed
    for junk in ("神仙庇佑", "好运连连", "不花钱", "戳进来看看", "别逼我跪"):
        assert junk not in cleaned
    assert "我本是杭州城" in cleaned


def test_clean_summary_strips_long_bracket_tags():
    summary = "【双男主+位高权重+娱乐圈+团宠+主受】南溪幼年失怙，寄居在叔叔家里，后来跟他哥哥一起进了娱乐圈。"
    cleaned, changed = clean_summary(summary)
    assert changed
    assert "双男主" not in cleaned and "团宠" not in cleaned and "主受" not in cleaned
    assert "南溪" in cleaned


def test_summary_of_prefers_book_intro_after_meta():
    head = (
        "[仙侠魔幻] 《儿子你好，我是你娘》作者：三红又七绿【完结+番外】 "
        "晋江VIP2026-02-26完结 总书评数：3599 当前被收藏数：10288 文章积分：160,984,560\n"
        "本书简介：\n"
        "文案\n"
        "沈青梧穿成书里同名同姓的炮灰女配，只想安安稳稳种田养崽。\n"
        "内容标签：穿越 种田文\n"
    )
    summary = summary_of(head)
    assert summary.startswith("沈青梧")


# ---------- 正文中间夹缝清洗 ----------

def test_clean_body_drops_nav_and_signoff_lines():
    body = (
        "他推开门，外面正下着瓢泼大雨，屋檐下挂着成串的水珠。\n"
        "上一章 下一章 返回目录 加入书签\n"
        "这一日他收拾好行囊，辞别师父，独自下山去往县城。\n"
        "整理：蓝生 校对：阿白\n"
        "走到街口时，迎面撞上一个挑担的货郎。\n"
    )
    cleaned, removed, spans, dropped = clean_body(body)
    assert "上一章" not in cleaned and "返回目录" not in cleaned
    assert "整理：蓝生" not in cleaned
    assert "他推开门" in cleaned and "走到街口" in cleaned
    assert removed == 2


def test_clean_body_keeps_long_story_line_with_junk_word():
    line = "他在灯下慢慢整理好散乱的书页，又把窗户关上，这才吹熄了油灯准备歇息。"
    assert not is_body_ad_line(line)
    cleaned, _, _, _ = clean_body(line)
    assert "整理好散乱的书页" in cleaned


def test_clean_body_strips_inline_homophone_group():
    body = "众人说笑一番便各自回房。秋秋群一二三四五六七八九，欢迎来唠。\n" \
           "次日清晨，山间薄雾还没散尽，他已动身启程。\n"
    cleaned, removed, spans, _ = clean_body(body)
    assert "秋秋群" not in cleaned and "一二三四五六七八九" not in cleaned
    assert "次日清晨" in cleaned
    assert spans >= 1


def test_clean_body_keeps_plain_story():
    body = "夜色渐深，万籁俱寂，唯有窗前一盏孤灯还亮着。\n他合上书卷，沉沉睡去。\n"
    cleaned, removed, spans, _ = clean_body(body)
    assert removed == 0 and spans == 0
    assert cleaned == body.strip()


def test_clean_summary_strips_high_circle_number():
    summary = "⒑③2524937 【王妃x侍卫】如月初嫁进王府，靖王夜夜搂着她的腰。"
    cleaned, changed = clean_summary(summary)
    assert changed
    assert "2524937" not in cleaned and "⒑" not in cleaned and "③" not in cleaned
    assert "王妃" in cleaned


def test_clean_summary_strips_deco_prefixed_group():
    summary = "ღ⑨54318008 小千岁喜欢陈将军家长子，几次三番试图打发掉那个庶女。"
    cleaned, changed = clean_summary(summary)
    assert changed
    assert "54318008" not in cleaned and "ღ" not in cleaned
    assert "小千岁" in cleaned


def test_clean_summary_strips_mixed_group_prefix():
    summary = "群①，1037⑨6821看，后张 煦煦隆冬 弟弟是明星，哥哥是普通编辑。"
    cleaned, changed = clean_summary(summary)
    assert changed
    assert "1037" not in cleaned and "6821" not in cleaned and "①" not in cleaned
    assert "煦煦隆冬" in cleaned


def test_clean_summary_strips_work_number_brackets():
    summary = "本文是柏无憾太太的百香果（作品编号：250324）副cp衍生篇酒与酒（作品编号：44411）。"
    cleaned, changed = clean_summary(summary)
    assert changed
    assert "250324" not in cleaned and "44411" not in cleaned
    assert "作品编号" not in cleaned and "（：" not in cleaned


def test_clean_summary_recognises_site_byline():
    summary = "制作网站 炽天使书城 故事地点 大陆 扫描人员 阿白 一个穿越到异世大陆的故事。"
    cleaned, changed = clean_summary(summary)
    assert changed
    for junk in ("制作网站", "炽天使书城", "扫描人员"):
        assert junk not in cleaned, junk
    assert "穿越到异世" in cleaned


def test_body_keeps_weibo_props_in_dialogue():
    """微博作为剧情道具词（对话、章标题）不能被当成广告行删掉。"""
    plot_lines = [
        "江浩辰拿出手机，打开微博，看到了热搜。",
        "第80章 江影帝发微博",
        "“陈助理，我微博密码多少？”",
        "如今的池元，微博上也有几十万粉丝了。",
    ]
    for line in plot_lines:
        assert not is_body_ad_line(line), f"剧情道具词被误判广告：{line}"


def test_body_still_recognises_weibo_promo():
    """真微博引流仍要认成广告。"""
    assert is_ad_line("更多好看小说资源分享与影视尽在微博 种草小呆萌")


def test_body_keeps_chapter_title_with_note_words():
    """章标题即便带「加更/排雷/预收」等字样也不能被作者话规则删掉。"""
    chapter_titles = [
        "第26章 惩罚（微h） 800珠加更",
        "第3章 预收番外",
        "Chapter 12 排雷预警",
    ]
    for title in chapter_titles:
        assert not is_body_ad_line(title), f"章标题被误判广告：{title}"


def test_body_keeps_author_note_label_line():
    """纯【作者有话说】这类标签标记行要保留，不当广告删。"""
    labels = [
        "【作者有话说】",
        "【作者的话】",
        "【作话】",
        "［作者有话说］",
        "【作者留言】",
    ]
    for line in labels:
        assert not is_body_ad_line(line), f"作者话标签被误判广告：{line}"


def test_clean_body_keeps_label_but_drops_url():
    """集成：作者话标签行保留，头尾下载站网址仍删。"""
    body = (
        "推荐一个小说下载必备网址：www.799txt.com\n"
        "【作者有话说】\n"
        "一篇养成系小短文，祝大家食用愉快。\n"
        "他推开门，夜色正浓。\n"
        "推荐一个小说下载必备网址：www.799txt.com\n"
    )
    cleaned, removed, _, dropped = clean_body(body)
    assert "【作者有话说】" in cleaned
    assert "一篇养成系小短文" in cleaned
    assert "799txt" not in cleaned
    assert removed == 2


# ---------- 第四轮误伤摸底：子串裸词 / 道具词 / 标签变体 ----------

def test_body_keeps_substring_prone_plot_lines():
    """容易被子串切中的剧情句不能判成广告：原本站→本站、今天猫泽→天猫、这种草芥→种草。"""
    plot_lines = [
        "原本站立的地方，是一堆骨头堆在地上。",
        "原本站在一旁没说话的贺焰，突然动了。",
        "今天猫泽专门邀请了老兽人来谈论洪水的事情。",
        "宋溪好像习惯不了这种草芥人命的行为。",
    ]
    for line in plot_lines:
        assert not is_body_ad_line(line), f"子串误伤：{line}"


def test_body_keeps_wechat_props_in_narrative():
    """正文叙述/对话里的微信道具不删；只有带号的引流微信才认。"""
    plot_lines = [
        "他摸出手机给贺铭发了条微信：",
        "青年注销了微信号，谁也联系不上。",
        "傍晚，闻途给他发来微信：",
    ]
    for line in plot_lines:
        assert not is_body_ad_line(line), f"微信道具误伤：{line}"
    # 带号的引流微信仍认
    assert is_body_ad_line("微信号：dm4567d，加群看更多")


def test_body_keeps_author_note_label_variants():
    """作者话标签变体：emoji 前缀、圆括号、冒号带内容，整行保留。"""
    labels = [
        "【📢作者有话说】",
        "（作者有话说，主角均已成年。）",
        "作者有话说：邬玉比冯恕小两岁。",
        "【作者有话说，本文主角均已成年。】",
    ]
    for line in labels:
        assert not is_body_ad_line(line), f"作者话标签变体被误删：{line}"


def test_body_reading_notes_are_not_auto_dropped():
    """排雷/请假/作话/BGM/捉虫等阅读说明不进自动删，留复核工作台。"""
    reading_notes = [
        "PS：有错字或是bug剧情的话可以捉虫哦~",
        "更新时间请看请假条（鞠躬",
        "部分章节作话会有本章BGM，可以搭配食用~",
        "*具体排雷在章1作话",
    ]
    for line in reading_notes:
        assert not is_body_ad_line(line), f"阅读说明被自动删：{line}"


def test_body_market_promo_still_recognised():
    """作者推广/求票/入V通知仍判营销删行。"""
    assert is_body_ad_line("预收文：《谁在觊觎漂亮小哑巴》求收藏！")
    assert is_body_ad_line("感谢在2024-01-17期间为我投出霸王票的小天使")
    assert is_body_ad_line("明天入v！会更新六千字的一大章")


def test_body_keeps_residual_false_positives():
    """残留误伤回归：裸「微」不被当微信号；裸分享/制作接正文不当落款。"""
    assert not HOMOPHONE_AD.search("略微dirty talk预警")
    assert not SIGN_OFF.search("分享音乐-《如风》王菲")
    assert not SIGN_OFF.search("制作成本一千多万——")
    assert not SIGN_OFF.search("分享几个我在做资料调查时的数据：")
    # 真落款仍认
    assert SIGN_OFF.search("整理：蓝生 校对：阿白")


def test_default_drop_rule_split():
    """复核默认裁决分级：强匹配/谐音/落款/营销默认删除；站点菜单/词库附加默认保留。"""
    assert {"strong", "homophone", "signoff", "market"} <= DEFAULT_DROP_RULES
    assert "nav" not in DEFAULT_DROP_RULES
    assert "extra" not in DEFAULT_DROP_RULES
