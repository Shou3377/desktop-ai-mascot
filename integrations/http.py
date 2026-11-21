"""外部サービス連携で共通に使う定義。"""

# 外部 API へ送る User-Agent。個人情報 (名前・メールアドレス等) は含めない。
USER_AGENT = "DesktopMascot/0.1 (personal desktop assistant; python-requests)"


class LookupError_(Exception):
    """調べものに失敗した (ユーザーに表示できる日本語メッセージを持つ)。

    組み込みの LookupError と区別するため末尾に _ を付けている。
    """
