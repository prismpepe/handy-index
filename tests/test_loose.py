import hs_index
import hs_text

K = hs_index.Index.series_key


def test_記号と空白と全半角の違いは_同じ系列():
    a = K("理事会（定例）議事録_2025年10月")
    for t in ("理事会(定例)議事録 2025年11月", "理事会〔定例〕議事録／2025-12", "理事会「定例」議事録 − 2025.9", "理事会 定例 議事録"):
        assert K(t) == a, t
    assert K("ＡＢＣ／報告書 第3回") == K("abc報告書_第４回")


def test_区別する設定では_これまでどおり():
    assert K("理事会/議事録", False) != K("理事会議事録", False)


def test_長音は残す():
    assert hs_text.loose("サーバー") != hs_text.loose("サーバ")


def test_違う名前は_まとめない():
    assert K("理事会議事録") != K("総会議事録")
