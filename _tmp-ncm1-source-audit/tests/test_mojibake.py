"""乱码文件名还原：GBK 名字被当西文编码存下来后能不能原样救回来。"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from novelcloud.modules.identify import parse_filename  # noqa: E402
from novelcloud.modules.mojibake import decode_mojibake, fix_path, looks_mojibake  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402

# 取自真实库（F:\NCM\data\Database\library.db）的 4 条样本
RAW = [
    ("í╢▓╢╖τí╖BY░ó┬▐╡─▓╗┐╔─▄╨╘ú¿╧╓┤·╢╝╩╨HE │¼╟ε├└╚╦╣ÑX▓í╜┐┼«═⌡╩▄ ╞╞╛╡╓╪╘▓ ╙╨┼░ "
     "╡┌╥╗╚╦│╞ ╩▄╚²╣█╙╨╩▒║≥╙╨╡π╬╩╠Γú⌐.txt",
     "《捕风》BY阿罗的不可能性（现代都市HE 超穷美人攻X病娇女王受 破镜重圆 有虐 第一人称 受三观有时候有点问题）.txt"),
    ("í╢▓╗╩╟╦╡║├╧╚╗Θ║≤╦ª┬≡ú┐í╖BY╡╧┐╦╤≥╫╨ú¿╧╓┤·HE ╔ε╟Θ▒≡┼ñ╣ÑX│╒╟Θ╬┬┼»╩▄ ╠≡│Φ "
     "╬ó╣╖╤¬ ╬▐┤≤┼░ ▒╛╓╩╩╟╦½╧≥░╡┴╡╙╨╬≤╗ßú⌐.txt",
     "《不是说好先婚后甩吗？》BY迪克羊仔（现代HE 深情别扭攻X痴情温暖受 甜宠 微狗血 无大虐 本质是双向暗恋有误会）.txt"),
    ("í╢▓╗╤º╧░╛═╚Ñ╒¿╩└╜τúíí╖BY ERLI╞╜║Γú¿┐∞┤⌐HE ╬┬╚ß╠σ╠∙┤≤╕τ╣ÑX├µ╬▐▒φ╟Θ┤≤└╨╩▄ "
     "╟┐╟┐ ╩▄║═╣Ñ║▄╛├╓«╟░╛═╚╧╩╢╗╣╛╚┴╦╦√ú⌐.txt",
     "《不学习就去炸世界！》BY ERLI平衡（快穿HE 温柔体贴大哥攻X面无表情大佬受 强强 受和攻很久之前就认识还救了他）.txt"),
    ("í╢▓∙╩║╣┘╤°╬╥─╟╨⌐─Ω[┐∞┤⌐]í╖BY╝≥░║ú¿┐∞┤⌐HE ╫╘╫≈╢α╟Θ╔º╢╧═╚╛½╖╓╣ÑX╢α├µ╠σ╦╦╠≡╞ñ╩▄ "
     "╩▄╔φ┼√╨í╢»╬∩║═╚╦└α╦½├µ┬φ╝╫ ╓╬╙· ═Ω│╔╨í╢»╬∩╡─╘╕═√ú⌐.txt",
     "《铲屎官养我那些年[快穿]》BY简昂（快穿HE 自作多情骚断腿精分攻X多面体怂甜皮受 受身披小动物和人类双面马甲 治愈 完成小动物的愿望）.txt"),
]


def test_real_samples_decoded():
    for raw, want in RAW:
        assert decode_mojibake(raw) == want


def test_normal_names_untouched():
    for name in ["《捕风》BY阿罗的不可能性（现代都市HE）.txt", "Stand by Me.txt",
                 "【XIUSE】羞射12月3更.7z", "白日梦.txt", "nfkfndj - 夏夜心动.txt"]:
        assert decode_mojibake(name) == name
        assert not looks_mojibake(name)


def test_short_ascii_art_untouched():
    assert decode_mojibake("╔══╗.txt") == "╔══╗.txt"


def test_parse_filename_uses_decoded_name(tmp_path):
    rules = RuleStore(tmp_path / "rules.json")
    ident = parse_filename(RAW[2][0], rules)
    assert "炸世界" in ident.title
    assert ident.author.startswith("ERLI")


def test_fix_path_renames_file():
    temp = Path(tempfile.mkdtemp(prefix="_moji_"))
    raw_name = RAW[3][0]
    target = temp / raw_name
    target.write_text("x", encoding="utf-8")
    fixed = fix_path(target)
    assert fixed.name.startswith("《铲屎官养我那些年")
    assert fixed.exists() and not target.exists()


def test_fix_path_keeps_name_when_collides():
    temp = Path(tempfile.mkdtemp(prefix="_moji2_"))
    raw_name = RAW[0][0]
    fixed_name = RAW[0][1]
    (temp / raw_name).write_text("a", encoding="utf-8")
    (temp / fixed_name).write_text("b", encoding="utf-8")
    got = fix_path(temp / raw_name)
    assert got.name != fixed_name and "（2）" in got.name
