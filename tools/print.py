#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Друковане меню в PDF — з того самого каталогу, що й сторінки для QR.

Сайт і друк розходяться легко: хтось правит ціну в адмінці, а картка на
столі місяцями каже своє. Тому друк збирається з `data/menu.json` тією ж
командою, що й сторінки, — лишається тільки віднести файл у друкарню.

Чим це не сторінка меню:
  — папір темний, а не кремовий: картка на столі має читатися при свічці;
  — знижкових цін тут немає зовсім. Надруковане живе довго, а знижка —
    справа розкладу й кнопки в адмінці; друкуємо тільки повну ціну;
  — вимкнені позиції не потрапляють, як і на сайт.

Шрифт зашитий у сторінку байтами з `tools/print-fonts`: друкарня відкриє
файл на своїй машині, де Cormorant Garamond ніхто не ставив.

    python3 tools/print.py            # усі три мови
    python3 tools/print.py ru         # лише російська
"""

import base64
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MENU = json.loads((ROOT / "data" / "menu.json").read_text(encoding="utf-8"))
UI = json.loads((ROOT / "data" / "ui.json").read_text(encoding="utf-8"))
FONTS = ROOT / "tools" / "print-fonts"
OUT = ROOT / "print"

LANGS = ["ru", "en", "uk"]

# Друкуємо те, що вже відкрите. Меню з позначкою «soon» не збирається й на
# сайті — на папері йому тим більше нема чого робити.
MENUS = [m for m in MENU["menus"] if not m.get("soon")]

TITLE = {
    "ru": "Меню", "en": "Menu", "uk": "Меню",
}
TAGLINE = {
    "ru": "Кухня, бар и кальяны · Лондон",
    "en": "Kitchen, bar and hookah · London",
    "uk": "Кухня, бар і кальяни · Лондон",
}
FINE = {
    "ru": "Цены в фунтах стерлингов. Меню справочное — заказ принимает официант.",
    "en": "Prices are in pounds sterling. The menu is for reference — your server takes the order.",
    "uk": "Ціни у фунтах стерлінгів. Меню довідкове — замовлення приймає офіціант.",
}
AGE = {
    "ru": "Алкоголь и табак — только совершеннолетним.",
    "en": "Alcohol and tobacco — over-18s only.",
    "uk": "Алкоголь і тютюн — лише повнолітнім.",
}


# --------------------------------------------------------------- дрібниці --
def e(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def pick(field, lang):
    if not field:
        return ""
    if isinstance(field, str):
        return field
    return field.get(lang) or field.get("en") or next(iter(field.values()), "")


def money(pence):
    return "£" + f"{pence / 100:.2f}".rstrip("0").rstrip(".")


def t(key, lang):
    entry = UI.get(key, {})
    return entry.get(lang) or entry.get("en") or key


def shown(items):
    return [i for i in items if i.get("state", "available") != "hidden"]


# ------------------------------------------------------------------ шрифт --
def font_css():
    """Cormorant Garamond байтами в самій сторінці.

    Google віддає окремий файл на кожен субсет; нам треба кирилиця й
    латиниця, решта (вʼєтнамська, розширення) — зайва вага у файлі, який
    поїде в друкарню поштою."""
    css = (FONTS / "cormorant.css").read_text(encoding="utf-8")
    blocks = re.findall(r"/\* ([a-z-]+) \*/\s*(@font-face \{.*?\})", css, re.S)
    out, cache = [], {}
    for subset, block in blocks:
        if subset not in ("cyrillic", "latin"):
            continue
        url = re.search(r"url\((https://[^)]+)\)", block).group(1)
        name = url.rsplit("/", 1)[-1]
        if name not in cache:
            raw = (FONTS / name).read_bytes()
            cache[name] = "data:font/woff2;base64," + base64.b64encode(raw).decode()
        out.append(block.replace(url, cache[name]))
    return "\n".join(out)


# ---------------------------------------------------------------- позиція --
ML_STEP = re.compile(r"^\d+\s*ml$", re.I)


def printed_choices(opt):
    """Драбинку обʼємів на папері не друкують.

    У барі наливають 50, 100, 150, 200, 250 і 300 мл, і всі шість рядків у
    кожної пляшки перетворюють меню на прайс-лист. Лишаємо перший крок і
    пляшку — решту гість спитає в бармена, як і в друкованому меню, де
    стоїть «£13 | Bottle £230»."""
    choices = opt.get("choices") or []
    if opt.get("key") != "size":
        return choices
    steps = [c for c in choices if ML_STEP.match(pick(c.get("name"), "en"))]
    if len(steps) < 3:
        return choices
    return [steps[0]] + [c for c in choices if c not in steps]


def option_line(opt, lang):
    """Варіанти одним рядком: «Обʼём: 50 мл £13 · Бутылка £230».

    Ціну пишемо лише там, де вона своя. Варіант без ціни — це вибір, а не
    доплата, і £ біля нього збивав би з пантелику."""
    bits = []
    for choice in printed_choices(opt):
        name = pick(choice.get("name"), lang)
        price = choice.get("price_pence")
        bits.append(f"{e(name)} <b>{e(money(price))}</b>" if price else e(name))
    label = e(t(opt["label"], lang))
    extra = (f" +{e(money(opt['add_pence']))}" if opt.get("add_pence") else "")
    return f'<p class="opt"><span class="opt__k">{label}{extra}:</span> ' \
           + " · ".join(bits) + "</p>"


def item_html(item, lang):
    desc = pick(item.get("desc"), lang)
    # Хвіст після « · » — примітка на весь розділ: на сайті вона стоїть над
    # позиціями, і дублювати її в кожній картці ні до чого.
    desc = desc.split(" · ")[0]

    out = ['<div class="row">',
           '<div class="row__head">',
           f'<span class="row__name">{e(item["name"])}</span>',
           '<span class="row__dots"></span>',
           f'<span class="row__price">{e(money(item["price_pence"]))}</span>',
           "</div>"]
    if desc:
        body, dash, taste = desc.partition(" — ")
        line = e(body) + (f' <i>— {e(taste)}</i>' if dash else "")
        out.append(f'<p class="row__desc">{line}</p>')
    for opt in item.get("options") or []:
        out.append(option_line(opt, lang))
    out.append("</div>")
    return "".join(out)


def section_note(items, lang):
    """Примітка, спільна для всього розділу, — той самий хвіст після « · »."""
    tails = []
    for i in items:
        desc = pick(i.get("desc"), lang)
        head, sep, tail = desc.partition(" · ")
        tails.append(tail if sep else "")
    tails = [x for x in tails if x]
    if len(tails) < 2 or any(x != tails[0] for x in tails):
        return ""
    return f'<p class="note">{e(tails[0])}</p>'


def damages_html(lang, stem):
    block = MENU.get("damages") or {}
    if stem not in (block.get("menus") or []) or not block.get("items"):
        return ""
    rows = "".join(
        '<div class="row__head">'
        f'<span class="row__name">{e(pick(row["name"], lang))}</span>'
        '<span class="row__dots"></span>'
        f'<span class="row__price">{e(money(row["price_pence"]))}</span>'
        "</div>"
        for row in block["items"])
    return ('<section class="sec sec--damages">'
            f'<h2 class="sec__title">{e(pick(block.get("title"), lang))}</h2>'
            f'<p class="note">{e(pick(block.get("note"), lang))}</p>'
            f"{rows}</section>")


# ------------------------------------------------------------------ аркуш --
def menu_html(menu, lang):
    cats = {c["key"]: c for c in MENU["categories"]}
    sections = []
    for key in menu["categories"]:
        items = shown([i for i in MENU["items"] if i["category"] == key])
        if not items:
            continue
        sections.append(
            '<section class="sec">'
            f'<h2 class="sec__title">{e(pick(cats[key]["names"], lang))}</h2>'
            + section_note(items, lang)
            + "".join(item_html(i, lang) for i in items)
            + "</section>")

    # Кальяни — це дві позиції. Дві колонки на весь аркуш перетворили б їх
    # на дві самотні плями по краях, тож рідке меню йде однією колонкою
    # посередині: так порожнеча читається як повітря, а не як недогляд.
    count = sum(len(shown([i for i in MENU["items"] if i["category"] == k]))
                for k in menu["categories"])
    slim = count <= 6

    rule = pick(((MENU.get("promo") or {}).get("menus") or {}).get(menu["stem"], {}).get("note"), lang)
    return (f'<article class="sheet{" sheet--slim" if slim else ""}">'
            f'<header class="head">'
            f'<div class="head__rule"></div>'
            f'<h1 class="head__title">{e(pick(menu["title"], lang))}</h1>'
            f'<p class="head__tag">{e(TAGLINE[lang])}</p>'
            f'<div class="head__rule"></div>'
            f"</header>"
            + (f'<p class="promo">{e(rule)}</p>' if rule else "")
            + f'<div class="cols">{"".join(sections)}</div>'
            + damages_html(lang, menu["stem"])
            + f'<footer class="foot"><span>{e(AGE[lang])}</span>'
              f'<span>{e(FINE[lang])}</span></footer>'
            + "</article>")


def document(lang):
    return f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<title>{e(TITLE[lang])}</title>
<style>
{font_css()}

/* Темний папір — це не мода: картку читають при свічці, і світлий аркуш у
   півтемряві світиться плямою. Золото лишилося те саме, що на сайті, щоб
   меню на столі й меню в телефоні впізнавалися як одне. */
:root {{
  --ink:   #14110c;
  --paper: #f1e9d8;
  --muted: #a99c84;
  --faint: #7d735f;
  --gold:  #c6a662;
  --line:  rgba(198, 166, 98, .34);
}}
@page {{ size: A4 portrait; margin: 15mm 13mm 13mm; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; }}
body {{
  background: var(--ink);
  color: var(--paper);
  font-family: "Cormorant Garamond", Georgia, serif;
  -webkit-print-color-adjust: exact;
  print-color-adjust: exact;
}}

/* Висоту аркушу не задаємо: хай колонки самі переливаються зі сторінки на
   сторінку. Варто поставити min-height — і шапка лишиться на першій
   сторінці сама, а меню почнеться з другої. */
.sheet {{ break-after: page; }}

/* Смугу полів тло сторінки не фарбує — ні з body, ні з html: у друці це
   ділянка самого аркуша. Тому під текст лягає окрема підкладка. Вона
   fixed, а отже друкується на кожній сторінці, і виступає за поля рівно
   на їхню ширину — так темне йде під обріз, а текст лишається у полях. */
.bleed {{
  position: fixed;
  top: -15mm; left: -13mm;
  width: 210mm; height: 297mm;
  background: var(--ink);
  z-index: -1;
}}
.sheet:last-child {{ break-after: auto; }}

/* ------------------------------------------------------------ шапка --- */
.head {{ text-align: center; margin-bottom: 5mm; }}
/* Ромб у розриві лінійки — той самий знак, що розділяє блоки на сайті. */
.head__rule {{
  height: 1px;
  background: var(--line);
  position: relative;
  margin: 0 6mm;
}}
.head__rule::after {{
  content: "";
  position: absolute;
  left: 50%;
  top: -2.1px;
  width: 5px; height: 5px;
  margin-left: -2.5px;
  background: var(--gold);
  transform: rotate(45deg);
}}
.head__title {{
  margin: 4.5mm 0 1.5mm;
  font-size: 34pt;
  font-weight: 300;
  letter-spacing: .3em;
  text-transform: uppercase;
  text-indent: .3em;          /* остання літера теж має свій простір */
  line-height: 1;
}}
.head__tag {{
  margin: 0 0 4.5mm;
  font-size: 10.5pt;
  font-style: italic;
  color: var(--muted);
}}
.promo {{
  margin: 0 0 5mm;
  padding: 2mm 4mm;
  border-left: 1.5px solid var(--gold);
  background: rgba(198, 166, 98, .07);
  font-size: 9.5pt;
  font-style: italic;
  color: var(--muted);
}}

/* ------------------------------------------------------------ колонки --- */
/* Дві колонки — не щоб зекономити папір, а щоб рядок лишався коротким:
   на всю ширину A4 око губить, до якої назви належить ціна. */
.cols {{
  column-count: 2;
  column-gap: 9mm;
}}
/* Усе, що в рідкому меню несе текст, тримається однієї міри: і колонка, і
   блок за розбите. Інакше табличка за розбите розʼїхалася б на всю ширину
   під вузькою колонкою кальянів. */
.sheet--slim .cols {{ column-count: 1; }}
.sheet--slim .cols,
.sheet--slim .sec--damages {{ max-width: 118mm; margin-left: auto; margin-right: auto; }}
/* Розділ через колонку переливається вільно: «Крепкое» вище за колонку, і
   заборона розриву всередині зганяла б його цілком на наступну сторінку,
   лишаючи попередню порожньою. Бережемо лише дрібне — заголовок від своїх
   перших рядків і позицію від самої себе. */
.sec {{ margin: 0 0 6mm; }}
.sec__title {{
  margin: 0 0 2.5mm;
  padding-bottom: 1.2mm;
  border-bottom: 1px solid var(--line);
  font-family: Inter, "Helvetica Neue", Arial, sans-serif;
  font-size: 8pt;
  font-weight: 600;
  letter-spacing: .22em;
  text-transform: uppercase;
  color: var(--gold);
  break-after: avoid;
}}
.note {{
  margin: 0 0 2.5mm;
  font-size: 8.5pt;
  font-style: italic;
  color: var(--faint);
}}

/* ------------------------------------------------------------ позиція --- */
.row {{ break-inside: avoid; margin: 0 0 2.6mm; }}
/* Крапки між назвою та ціною тягне сам рядок: так ціна стоїть у колонці,
   хоч би якою довгою була назва. */
.row__head {{ display: flex; align-items: baseline; gap: 1.5mm; }}
.row__name {{ font-size: 12pt; }}
.row__dots {{
  flex: 1 1 auto;
  border-bottom: 1px dotted rgba(198, 166, 98, .4);
  transform: translateY(-1.2mm);
}}
.row__price {{ font-size: 12pt; color: var(--gold); white-space: nowrap; }}
.row__desc {{
  margin: .4mm 0 0;
  font-size: 9pt;
  line-height: 1.3;
  color: var(--muted);
}}
.row__desc i {{ color: var(--faint); }}
.opt {{
  margin: .4mm 0 0;
  font-size: 8.5pt;
  line-height: 1.3;
  color: var(--faint);
}}
.opt__k {{
  font-family: Inter, "Helvetica Neue", Arial, sans-serif;
  font-size: 6.6pt;
  font-weight: 600;
  letter-spacing: .12em;
  text-transform: uppercase;
  color: var(--gold);
}}
.opt b {{ color: var(--muted); font-weight: 400; }}

/* За розбите — наприкінці аркуша й на всю ширину: це не позиція меню, і
   стояти в колонці поруч із кальянами воно не має. */
.sec--damages {{
  margin: 6mm 0 0;
  padding-top: 3mm;
  border-top: 1px solid var(--line);
}}

.foot {{
  margin-top: 6mm;
  padding-top: 2.5mm;
  border-top: 1px solid var(--line);
  display: flex;
  justify-content: space-between;
  gap: 6mm;
  font-size: 8pt;
  font-style: italic;
  color: var(--faint);
}}
</style>
</head>
<body><div class="bleed"></div>{"".join(menu_html(m, lang) for m in MENUS)}</body>
</html>"""


# ------------------------------------------------------------------ збірка --
CHROME = next((p for p in [
    Path("/opt/pw-browsers/chromium-1243/chrome-linux64/chrome"),
    Path("/usr/bin/chromium"), Path("/usr/bin/google-chrome"),
] if p.exists()), None)


def main():
    langs = sys.argv[1:] or LANGS
    OUT.mkdir(exist_ok=True)
    for lang in langs:
        html = OUT / f"menu-{lang}.html"
        pdf = OUT / f"menu-{lang}.pdf"
        html.write_text(document(lang), encoding="utf-8")
        if not CHROME:
            print(f"{html.name} — Chromium не знайдено, PDF не зібрано")
            continue
        subprocess.run([
            str(CHROME), "--headless", "--disable-gpu", "--no-sandbox",
            "--no-pdf-header-footer", "--run-all-compositor-stages-before-draw",
            "--virtual-time-budget=10000",
            f"--print-to-pdf={pdf}", html.as_uri(),
        ], check=True, capture_output=True)
        print(f"{pdf.name:16} {pdf.stat().st_size // 1024} КБ")


if __name__ == "__main__":
    main()
