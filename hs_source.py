"""検索結果から、元の文書（原本）の場所を求める。出典のコメント → 名前の規則、の順。"""
import os

_MAIL_EXT = (".msg", ".eml")


def original_of(md_path, origin=None):
    """(原本のパス, 根拠) を返す。分からなければ (None, "")。根拠: "隣の原本" / "出典（元のパス）" / "出典（入れ物）" / "名前の規則"。"""
    origin = origin or {}
    d, name = os.path.split(md_path)
    # 1. X.ext.md の隣の X.ext（zip の中・メールの添付の原本。元が .md なら X.md.md の隣の X.md）
    if name.lower().endswith(".md") and len(name) > 3:
        sib = os.path.join(d, name[:-3])
        if os.path.isfile(sib) and os.path.splitext(sib)[1]:
            return sib, "隣の原本"
    # 2. 出典コメント
    p = origin.get("path")
    if p and os.path.isfile(p):
        return p, "出典（入れ物）" if origin.get("container") else "出典（元のパス）"
    # 3. 名前の規則（出典のない .md）
    stem = name[:-3] if name.lower().endswith(".md") else name
    for ext in _MAIL_EXT + (".zip",):
        c = os.path.join(d, stem + ext)
        if os.path.isfile(c):
            return c, "名前の規則"
    try:
        sibs = [f for f in os.listdir(d) if os.path.splitext(f)[0] == stem and not f.lower().endswith(".md") and os.path.isfile(os.path.join(d, f))]
    except OSError:
        sibs = []
    if len(sibs) == 1:
        return os.path.join(d, sibs[0]), "名前の規則"
    return None, ""
