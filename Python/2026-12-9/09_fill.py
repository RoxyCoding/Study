# 第9問 穴埋め用：if / else による2分岐

# 大問1: 1行目(配布ハッシュ)と2行目(現在ハッシュ)が一致すれば "正常"、違えば "改ざん検知"
expected = input()
actual = input()
if ...:
    print("正常")
else:
    print("改ざん検知")

# 大問2: 3行目の整数(音量)が 0 以上なら "有効"、未満なら "無効"
vol = int(input())
if ...:
    print("有効")
else:
    print("無効")

# 大問3: 4行目の整数が偶数なら "偶数"、奇数なら "奇数"（% 2 == 0）
num = int(input())
if ...:
    print("偶数")
else:
    print("奇数")

# 大問4: 5行目の文字列が空文字 "" なら "未入力"、そうでなければ "入力あり"
text = input()
if ...:
    print("未入力")
else:
    print("入力あり")

# 大問5: 6行目の整数(サイズ)が 1024 以下なら "OK"、超えたら "サイズ超過"
size = int(input())
if ...:
    print("OK")
else:
    print("サイズ超過")
