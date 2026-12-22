# 🗃️ フォーマットラボ

📝 Markdown＋TOON の原稿 1 枚。🧰 CLI は手元で動かし、ページは読むだけ（ブラウザでは何も実行しない）。同じ原稿をリッチ端末でも読める。

## 🧰 CLI

```toon
blocks[2]:
  - type: table
    caption: 🧰 CLI
    headers[4]: 🧰,📄,🎯,🚫
    rows[3]:
      - [4]: 🔎 検査,inspect_format.py,Python・TOML の静的検査（構文・行・桁を JSON で）,ソースは実行しない
      - [4]: 🎞️ 計測,pptx_bench.py,Ironmate で Markdown → PPTX、構造検査、--preview で LibreOffice＋Poppler の全ページ PNG,既定の描画は未検証（unverified）
      - [4]: 🧾 照合,verify.py,benchmark.json と原稿・全ページ PNG の SHA-256 と順序,PNG の表示・PPTX の再描画は証明しない
  - type: links
    items[3]{label,href}:
      🔎 inspect_format.py,inspect_format.py
      🎞️ pptx_bench.py,pptx_bench.py
      🧾 verify.py,verify.py
```

## ▶️ 使い方

```bash
python inspect_format.py pyproject.toml
python pptx_bench.py slides.md --ironmate ../Ironmate --out result --preview
python verify.py result/benchmark.json --source slides.md --pages result/slide-*.png
```

📦 `format-lab.zip` は この原稿と 3 つの CLI。Python 3.12+ だけでオフラインに照合できる。

## 🧾 受領証（benchmark.json）

```toon
blocks[2]:
  - type: table
    caption: 🧾 benchmark.json の 3 段階
    headers[2]: 段階,✅ passed の条件
    rows[3]:
      - [2]: 🏭 generation,最終 PPTX があり、bytes と pptx_sha256 が記録済み
      - [2]: 🔍 inspection,generation が passed、Ironmate の slides が 1 枚以上
      - [2]: 🖼️ rendering,"--preview を要求、終了コード 0、slide-1.png から順に全ページの SHA-256"
  - type: badges
    items[4]:
      - text: passed
        status: pass
      - text: failed
        status: fail
      - not_run
      - page_count_mismatch
```

```toon
blocks[1]:
  - type: table
    caption: "🧾 verify.py の match: false"
    headers[2]: reason,意味
    rows[4]:
      - [2]: source_sha256_mismatch,"--source の原稿が記録と違う"
      - [2]: missing_png,記録されたページの PNG が足りない
      - [2]: unexpected_png,記録にない PNG が混ざっている
      - [2]: png_sha256_mismatch,PNG の中身が記録と違う
```

> [!NOTE]
> `match` は原稿と PNG の内容照合。PNG のデコード・表示や PPTX の再描画は証明しない。
