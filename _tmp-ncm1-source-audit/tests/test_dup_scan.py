"""查重：扫书头判同书。"""
from __future__ import annotations

from novelcloud.modules.dup_scan import DupScanner, fingerprint_text, jaccard

BODY_A = (
    "他推开门的时候，雨下得很大，屋檐下的水声连成一片，像是有人在楼上不停地倒水。"
    "林知意把伞收起来，靠在门边的墙角，鞋底带进来的泥水在地板上留了一串印子。"
    "屋里没有开灯，只有窗外的路灯光斜斜地照进来，把桌子上的那杯凉茶照得发白。"
    "她坐在沙发最里面的位置，膝盖上摊着一本翻到一半的书，却没有在看。"
    "他走过去，把外套挂在椅背上，说了一句很轻的话，轻到连自己都差点听不见。"
    "窗外有车经过，灯光扫过天花板，又很快消失，屋子里重新暗下来。"
)
STORY_A = f"""此文件由某某书友上传 网址：www.abc.com
第一章 重逢
{BODY_A}
林知意：你还是来了。
"""
STORY_A2 = f"""轻舞飞扬资源群 192605260 每日同步追更
第一章 重逢
本书名称: 暗河
本书作者: 风风
{BODY_A}
林知意：你还是来了。
"""
STORY_B = (
    "本书由某某整理，版权归作者所有\n第一章 出逃\n"
    "凌晨三点，仓库里的灯忽然亮了，三十七号货架上多了一个纸箱，箱口用胶带缠了三圈。"
    "值班的保安揉了揉眼睛，以为自己在做梦，又低头看了一眼手里的登记本。"
    "登记本上什么都没有，昨天最后一班的人签字的时候，还没有这个箱子。"
    "他沿着货架慢慢往前走，脚步声在空荡荡的仓库里回响，像有人在后面跟着他。"
    "箱子忽然晃了一下，里面的东西撞到纸板，发出很闷的一声。"
    "他停住脚步，手心全是汗，摸到腰间的对讲机，按了三次都没有按下去。"
    "仓库外的风把铁皮门吹得咣咣作响，远处传来狗叫，一声接着一声。"
    "他想起白天有人提过，三号库这两天不太平，丟了两箱货，监控也黑了一段。"
    "箱子又晃了一下，这次他听见里面有指甲刮纸板的声音，很轻，很慢。"
)
NAV_HEAD = (
    "暗恋成瘾【作品编号：203023】 连载中 投票 收藏到书柜 (428) 推荐 月票 "
    "打赏 加入书柜 最新章节 返回目录 上一章 下一章 手机阅读 作品编号 读者印象"
)


def test_fingerprint_strips_ads_and_metadata():
    fp = fingerprint_text(STORY_A2)
    assert fp["chapter"] == "第一章"
    assert "www.abc.com" not in fp["opening"]
    assert "本书作者" not in fp["opening"]
    assert "雨下得很大" in fp["opening"]
    assert "林知意" in fp["speakers"]


def test_same_story_with_different_ads_is_same():
    left, right = fingerprint_text(STORY_A), fingerprint_text(STORY_A2)
    result = DupScanner.compare(left, right)
    assert result["verdict"] == "same", result


def test_different_story_is_diff():
    left, right = fingerprint_text(STORY_A), fingerprint_text(STORY_B)
    result = DupScanner.compare(left, right)
    assert result["verdict"] == "diff", result


def test_navigation_head_is_unsure():
    left = fingerprint_text(STORY_A)
    right = fingerprint_text(NAV_HEAD + "\n第一章 重逢\n" + NAV_HEAD)
    result = DupScanner.compare(left, right)
    assert result["verdict"] == "unsure", result


def test_unreadable_side_is_unsure():
    left = fingerprint_text(STORY_A)
    right = {"ok": False}
    assert DupScanner.compare(left, right)["verdict"] == "unsure"


def test_jaccard_bounds():
    assert jaccard("同样的句子", "同样的句子") == 1.0
    assert jaccard("完全不同的内容", "另外一段毫无关系的文字") < 0.2
    assert jaccard("", "文字") == 0.0
