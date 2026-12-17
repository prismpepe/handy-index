"""ほかの Handy アプリ（Viewer ⇄ Editor）の実行ファイルを探して、ファイルを渡して起動する。

探す場所（上から。最初に見つかったもの）:
  1. 自分と同じフォルダー
  2. 自分のフォルダーと並ぶフォルダー（…\\MarkdownEditor\\MarkdownEditor.exe）、その dist
  3. 開発の並び（…\\MarkdownEditor\\dist\\MarkdownEditor.exe）
どこにも無ければ、探した場所を知らせる（勝手に別のアプリで開かない）。
"""
import os
import subprocess
import sys


def own_dir():
    return os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else sys.argv[0] or __file__))


def candidates(exe_name, base=None):
    base = base or own_dir()
    parent = os.path.dirname(base)
    stem = os.path.splitext(exe_name)[0]
    out = [os.path.join(base, exe_name), os.path.join(parent, stem, exe_name), os.path.join(parent, stem, "dist", exe_name),
           os.path.join(parent, exe_name), os.path.join(os.path.dirname(parent), stem, "dist", exe_name)]
    seen, res = set(), []
    for c in out:
        k = os.path.normcase(c)
        if k not in seen:
            seen.add(k)
            res.append(c)
    return res


def find(exe_name, base=None):
    return next((c for c in candidates(exe_name, base) if os.path.isfile(c)), None)


def launch(exe_name, path, base=None, label=None):
    """見つけて、path を渡して起動する。{"error": None} か {"error": 文面}。"""
    label = label or exe_name
    if not isinstance(path, str) or not os.path.exists(path):
        return {"error": "ファイルが見つかりません"}
    exe = find(exe_name, base)
    if not exe:
        return {"error": "%s（%s）が見つかりません。このアプリと同じフォルダー、または、並びのフォルダー（…\\%s\\）に置いてください。"
                % (label, exe_name, os.path.splitext(exe_name)[0])}
    subprocess.Popen([exe, os.path.abspath(path)], close_fds=True)
    return {"error": None}
