"""Desktop Mascot を exe (フォルダ形式) にビルドする。

使い方 (プロジェクトのルートで):
    .venv\\Scripts\\python tools\\build_exe.py            # dist\\DesktopMascot\\ に出力
    .venv\\Scripts\\python tools\\build_exe.py --copy-env # 手元の .env もコピーする

出力フォルダの構成:
    dist\\DesktopMascot\\
        DesktopMascot.exe   ← これを起動する
        _internal\\         ← Python・Qt などの実行に必要なファイル (触らない)
        .env.example        ← .env にコピーして API キー等を書く
        config\\persona.toml ← 人格・口調 (編集可)
        assets\\png\\        ← 立ち絵の PNG
        docs\\, README.md
        data\\               ← 初回起動時に作られる (会話履歴・設定・エラーログ)

.env (API キー) は既定ではコピーしない。exe フォルダを人に渡すときにキーが漏れないように。
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "DesktopMascot"
DIST = ROOT / "dist"
OUT = DIST / NAME

# このアプリでは使わない Qt モジュール (サイズ削減)
EXCLUDES = [
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.QtQuick", "PySide6.QtQml",
    "PySide6.QtQuickWidgets", "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtBluetooth", "PySide6.QtPositioning",
    "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner", "PySide6.QtOpenGL",
    "tkinter", "pytest",
]


def run_pyinstaller() -> None:
    cmd = [
        sys.executable, "-m", "PyInstaller", str(ROOT / "main.py"),
        "--name", NAME, "--noconfirm", "--clean", "--onedir", "--windowed",
        "--distpath", str(DIST), "--workpath", str(ROOT / "build"), "--specpath", str(ROOT / "build"),
        # exe 横に config/ が無いときの予備として、既定の人格設定を同梱する
        "--add-data", f"{ROOT / 'config' / 'persona.toml'}{';' if sys.platform == 'win32' else ':'}config",
    ]
    for module in EXCLUDES:
        cmd += ["--exclude-module", module]
    print("PyInstaller を実行しています (数分かかります)…")
    subprocess.run(cmd, check=True, cwd=ROOT)


def copy_user_files(copy_env: bool) -> None:
    """ユーザーが編集・差し替えるファイルを exe の横にコピーする (既存ファイルは上書きしない)。"""
    def copy(src: Path, dst: Path) -> None:
        if not src.exists():
            return
        if src.is_dir():
            for f in src.rglob("*"):
                if f.is_file():
                    copy(f, dst / f.relative_to(src))
            return
        if dst.exists():
            print(f"  そのまま残しました (既存): {dst.relative_to(OUT)}")
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    copy(ROOT / "config" / "persona.toml", OUT / "config" / "persona.toml")
    copy(ROOT / ".env.example", OUT / ".env.example")
    copy(ROOT / "README.md", OUT / "README.md")
    copy(ROOT / "docs", OUT / "docs")
    copy(ROOT / "assets" / "png", OUT / "assets" / "png")
    if copy_env:
        copy(ROOT / ".env", OUT / ".env")


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop Mascot を exe にビルドする")
    parser.add_argument("--copy-env", action="store_true", help="手元の .env (API キー入り) もコピーする")
    args = parser.parse_args()

    # 前回のビルド結果のうち、ユーザーのデータ (data/, .env, 編集した設定) は残したい
    keep = {}
    for rel in ("data", ".env", "config", "assets"):
        p = OUT / rel
        if p.exists():
            tmp = DIST / f"_keep_{rel.strip('.')}"
            if tmp.exists():
                shutil.rmtree(tmp) if tmp.is_dir() else tmp.unlink()
            shutil.move(str(p), str(tmp))
            keep[rel] = tmp
    try:
        run_pyinstaller()
    finally:
        OUT.mkdir(parents=True, exist_ok=True)
        for rel, tmp in keep.items():
            shutil.move(str(tmp), str(OUT / rel))
    copy_user_files(args.copy_env)

    print(f"\n完了: {OUT / (NAME + '.exe')}")
    if not (OUT / ".env").exists():
        print("※ .env はコピーしていません。dist\\DesktopMascot\\.env.example を .env にコピーして API キーを書くか、")
        print("   --copy-env を付けて再ビルドしてください。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
