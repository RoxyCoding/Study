# 第10問 穴埋め用：if / elif / else と論理演算子（and / or / not）

# 大問1: 1行目の整数(スコア)が 80以上:"高" / 50以上:"中" / それ以外:"低"
score = int(input())
if ...:
    print("高")
elif ...:
    print("中")
else:
    print("低")

# 大問2: 2行目の整数(音量)が 0以上 かつ 100以下 なら "範囲内"、それ以外は "範囲外"（and）
vol = int(input())
if ... and ...:
    print("範囲内")
else:
    print("範囲外")

# 大問3: 3行目の文字列(拡張子)が "json" または "ini" なら "対応"、それ以外は "非対応"（or）
ext = input()
if ... or ...:
    print("対応")
else:
    print("非対応")

# 大問4: 4行目の文字列が "locked" でない（not）なら "編集可"、そうでなければ "編集不可"
state = input()
if not (...):
    print("編集可")
else:
    print("編集不可")

# 大問5: 5行目(ハッシュ一致: "yes"/"no") と 6行目(署名一致: "yes"/"no")
# 両方 "yes" なら "完全一致"、片方だけ "yes" なら "一部不一致"、両方 "no" なら "重大異常"
hash_ok = input()
sign_ok = input()
if ...:
    print("完全一致")
elif ...:
    print("一部不一致")
else:
    print("重大異常")
