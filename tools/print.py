#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Друковане меню в PDF — з того самого каталогу, що й сторінки для QR.

Сайт і друк розходяться легко: хтось правит ціну в адмінці, а картка на
столі місяцями каже своє. Тому друк збирається з `data/menu.json` тією ж
командою, що й сторінки, — лишається тільки віднести файл у друкарню.

Рівно один аркуш A4 з двох боків. Лице — міцне й коктейлі, зворот —
пиво, вино й кальяни: так меню кладеться на стіл, а не гортається.
Розкладка жорстка, а не самоплинна, бо аркуш має лишатися аркушем, хоч
би скільки позицій увімкнули в адмінці.

Чим це не сторінка меню:
  — папір темний: картка на столі має читатися при свічці;
  — знижкових цін немає зовсім. Надруковане живе довго, а знижка — справа
    розкладу й кнопки в адмінці; друкуємо тільки повну ціну;
  — драбинки обʼємів немає: дві ціни в рядок, порція і пляшка, а що вони
    означають — написано над розділом;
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
FONTS = ROOT / "tools" / "print-fonts"
OUT = ROOT / "print"

LANGS = ["ru", "en", "uk"]

# Два боки аркуша. Розділи розписані руками, а не взяті з меню підряд:
# лице має закінчуватися коктейлями, а не обриватися на середині міцного.
SHEETS = [
    ["spirits", "signature", "cocktails"],
    ["beer-soft", "wine", "hot", "hookah"],
]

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
TITLE = {"ru": "Меню", "en": "Menu", "uk": "Меню"}
PRICES = {"ru": "Цены", "en": "Prices", "uk": "Ціни"}
BACK = {"ru": "Продолжение", "en": "Continued", "uk": "Продовження"}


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


def shown(key):
    return [i for i in MENU["items"]
            if i["category"] == key and i.get("state", "available") != "hidden"]


# ------------------------------------------------------------------ шрифт --
def font_css():
    """Cormorant Garamond байтами в самій сторінці.

    Google віддає окремий файл на кожен субсет; нам треба кирилиця й
    латиниця, решта — зайва вага у файлі, який поїде в друкарню поштою."""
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


# ------------------------------------------------------------------- ціни --
ML_STEP = re.compile(r"^\d+\s*ml$", re.I)


def price_pair(item, lang):
    """Дві ціни в рядок: порція і пляшка.

    Драбинку 50→300 мл на папері не друкують: шість рядків у кожної пляшки
    перетворюють меню на прайс-лист. Лишається перша порція й пляшка, а що
    саме означають ці два числа — сказано один раз над розділом."""
    size = next((o for o in item.get("options") or [] if o["key"] == "size"), None)
    priced = [c for c in (size or {}).get("choices", []) if c.get("price_pence")]
    if len(priced) < 2:
        return money(item["price_pence"]), None
    first, last = priced[0], priced[-1]
    pair = (pick(first.get("name"), lang), pick(last.get("name"), lang))
    return f'{money(first["price_pence"])} · {money(last["price_pence"])}', pair


def extras(item, lang):
    """Усе, що не ціна: смаки, стилі, бренди тютюну.

    На сайті в кожного такого рядка є свій золотий підпис — «СМАК:»,
    «ТЮТЮН:». На папері ці підписи перетворювали аркуш на рябизну, тож
    тут вони йдуть просто переліком через крапку, як продовження опису."""
    out = []
    for opt in item.get("options") or []:
        if opt["key"] == "size":
            continue
        names = [pick(c.get("name"), lang) for c in opt.get("choices") or []]
        if not names:
            continue
        line = " · ".join(names)
        if opt.get("add_pence"):
            line += f' +{money(opt["add_pence"])}'
        out.append(line)
    return out


# ---------------------------------------------------------------- розділи --
def item_html(item, lang):
    price, _ = price_pair(item, lang)
    desc = pick(item.get("desc"), lang).split(" · ")[0]

    out = ['<div class="row">',
           '<div class="row__line">',
           f'<span class="row__name">{e(item["name"])}</span>',
           '<span class="row__dots"></span>',
           f'<span class="row__price">{e(price)}</span>',
           "</div>"]
    if desc:
        body, dash, taste = desc.partition(" — ")
        out.append(f'<p class="row__desc">{e(body)}'
                   + (f" <i>— {e(taste)}</i>" if dash else "") + "</p>")
    for line in extras(item, lang):
        out.append(f'<p class="row__more">{e(line)}</p>')
    out.append("</div>")
    return "".join(out)


def section_note(key, items, lang):
    """Рядок під назвою розділу: що означають дві ціни, плюс спільна для
    всіх позицій примітка з каталогу (мікс до міцного, вибір смаку)."""
    bits = []
    for item in items:
        _, pair = price_pair(item, lang)
        if pair:
            # Два числа в рядку без пояснення — загадка. Кажемо просто:
            # «Цены: 50 мл · бутылка», і далі всі рядки читаються самі.
            bits.append(f"{PRICES[lang]}: {pair[0].lower()} · {pair[1].lower()}")
            break

    tails = []
    for i in items:
        _, sep, tail = pick(i.get("desc"), lang).partition(" · ")
        tails.append(tail if sep else "")
    tails = [x for x in tails if x]
    # Позиція без примітки не скасовує примітку розділу: наливку й домашню
    # горілку міксом не розбавляють, а решті шістнадцяти це правило писано.
    if len(tails) >= 2 and all(x == tails[0] for x in tails):
        bits.append(tails[0])

    # Правило знижки стоїть біля свого меню, а не одним рядком на аркуші:
    # у напоїв воно одне, у кальянів інше.
    menu = next((m for m in MENU["menus"] if key in m["categories"]), None)
    if menu and key == menu["categories"][0]:
        rule = pick(((MENU.get("promo") or {}).get("menus") or {})
                    .get(menu["stem"], {}).get("note"), lang)
        if rule and menu["stem"] != "bar":
            bits.append(rule)

    return f'<p class="sec__note">{e("  ·  ".join(bits))}</p>' if bits else ""


def section_html(key, lang):
    items = shown(key)
    if not items:
        return ""
    cat = next(c for c in MENU["categories"] if c["key"] == key)
    return ('<section class="sec">'
            f'<h2 class="sec__title">{e(pick(cat["names"], lang))}</h2>'
            + section_note(key, items, lang)
            + "".join(item_html(i, lang) for i in items)
            + "</section>")


def damages_html(lang):
    block = MENU.get("damages") or {}
    if not block.get("items"):
        return ""
    rows = "".join(
        '<div class="row__line">'
        f'<span class="row__name">{e(pick(row["name"], lang))}</span>'
        '<span class="row__dots"></span>'
        f'<span class="row__price">{e(money(row["price_pence"]))}</span>'
        "</div>"
        for row in block["items"])
    return ('<section class="sec">'
            f'<h2 class="sec__title">{e(pick(block.get("title"), lang))}</h2>'
            f'<p class="sec__note">{e(pick(block.get("note"), lang))}</p>'
            f"{rows}</section>")


# ------------------------------------------------------------------ аркуш --
def head_html(lang, front):
    """Лице — повна шапка, зворот — вузька. Зворот не має прикидатися
    початком: гість уже знає, що це те саме меню."""
    if front:
        rule = pick(((MENU.get("promo") or {}).get("menus") or {})
                    .get("bar", {}).get("note"), lang)
        return ('<header class="head">'
                '<div class="rule"></div>'
                f'<h1 class="head__title">{e(TITLE[lang])}</h1>'
                f'<p class="head__tag">{e(TAGLINE[lang])}</p>'
                '<div class="rule"></div>'
                + (f'<p class="head__rule-note">{e(rule)}</p>' if rule else "")
                + "</header>")
    return ('<header class="head head--back">'
            '<div class="rule"></div>'
            f'<p class="head__back">{e(BACK[lang])}</p>'
            "</header>")


def sheet_html(keys, lang, front):
    body = "".join(section_html(k, lang) for k in keys)
    if not front:
        body += damages_html(lang)
    return (f'<article class="sheet{"" if front else " sheet--back"}">'
            + head_html(lang, front)
            + f'<div class="cols">{body}</div>'
            + f'<footer class="foot"><span>{e(AGE[lang])}</span>'
              f'<span>{e(FINE[lang])}</span></footer>'
            + "</article>")


def document(lang):
    sheets = "".join(sheet_html(keys, lang, n == 0)
                     for n, keys in enumerate(SHEETS))
    return f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<title>{e(TITLE[lang])}</title>
<style>
{font_css()}

/* Золото й темінь ті самі, що на сайті: меню на столі й меню в телефоні
   мають упізнаватися як одне. */
:root {{
  --ink:   #14110c;
  --paper: #f1e9d8;
  --muted: #a4977f;
  --faint: #7a7059;
  --gold:  #c6a662;
  --line:  rgba(198, 166, 98, .3);
}}
/* Поля нульові, а відступи — всередині аркуша. Інакше смуга полів
   лишається білою: у друці це ділянка самого паперу, і тло сторінки її не
   фарбує, хоч як його задавай. */
@page {{ size: A4 portrait; margin: 0; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; }}
body {{
  background: var(--ink);
  color: var(--paper);
  font-family: "Cormorant Garamond", Georgia, serif;
  -webkit-print-color-adjust: exact;
  print-color-adjust: exact;
}}

/* Кожен бік — рівно один аркуш: свій розмір, свої відступи, своє тло під
   обріз. Висота точна, тож колонки заливаються в межах боку й нічого не
   перетікає на третю сторінку. */
.sheet {{
  width: 210mm;
  height: 297mm;
  padding: 12mm;
  background: var(--ink);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  break-after: page;
}}
.sheet:last-child {{ break-after: auto; }}

/* ------------------------------------------------------------ шапка --- */
.rule {{ height: 1px; background: var(--line); position: relative; }}
/* Ромб у розриві лінійки — той самий знак, що розділяє блоки на сайті. */
.rule::after {{
  content: "";
  position: absolute;
  left: 50%; top: -2.1px;
  width: 5px; height: 5px;
  margin-left: -2.5px;
  background: var(--gold);
  transform: rotate(45deg);
}}
.head {{ text-align: center; margin-bottom: 5mm; }}
.head__title {{
  margin: 5mm 0 2mm;
  font-size: 30pt;
  font-weight: 300;
  letter-spacing: .34em;
  text-indent: .34em;          /* остання літера теж має свій простір */
  text-transform: uppercase;
  line-height: 1;
}}
.head__tag {{
  margin: 0 0 5mm;
  font-size: 10pt;
  font-style: italic;
  color: var(--muted);
}}
.head__rule-note {{
  margin: 3mm 0 0;
  font-size: 9pt;
  font-style: italic;
  color: var(--gold);
}}
.head--back {{ margin-bottom: 5mm; }}
.head__back {{
  margin: 2.5mm 0 0;
  font-size: 8pt;
  letter-spacing: .3em;
  text-indent: .3em;
  text-transform: uppercase;
  color: var(--faint);
}}

/* ------------------------------------------------------------ колонки --- */
/* Дві колонки — не щоб зекономити папір, а щоб рядок лишався коротким: на
   всю ширину A4 око губить, до якої назви належить ціна. Волосяна лінія
   між ними тримає колонки нарізно без зайвої відстані. */
.cols {{
  flex: 1 1 auto;
  min-height: 0;
  column-count: 2;
  column-gap: 9mm;
  column-rule: 1px solid var(--line);
  /* Колонки рівняються за висотою: на звороті позицій менше, і залита
     перша колонка проти напівпорожньої другої читалася б як обрив. */
  column-fill: balance;
}}
.sec {{ margin: 0 0 5mm; }}
.sec__title {{
  margin: 0 0 1.5mm;
  font-family: Inter, "Helvetica Neue", Arial, sans-serif;
  font-size: 7.5pt;
  font-weight: 600;
  letter-spacing: .24em;
  text-transform: uppercase;
  color: var(--gold);
  break-after: avoid;
}}
.sec__note {{
  margin: 0 0 3mm;
  padding-top: 1.2mm;
  border-top: 1px solid var(--line);
  font-size: 8.5pt;
  font-style: italic;
  color: var(--faint);
  break-after: avoid;
}}

/* ------------------------------------------------------------ позиція --- */
.row {{ break-inside: avoid; margin: 0 0 2.5mm; }}
/* Крапки між назвою та ціною тягне сам рядок: так ціна стоїть у стовпчику,
   хоч би якою довгою була назва. */
.row__line {{ display: flex; align-items: last baseline; gap: 2mm; }}
.row__name {{ font-size: 12.5pt; line-height: 1.15; }}
.row__dots {{
  flex: 1 1 auto;
  align-self: center;
  border-bottom: 1px dotted rgba(198, 166, 98, .45);
}}
.row__price {{
  font-size: 11.5pt;
  color: var(--gold);
  white-space: nowrap;
  font-variant-numeric: lining-nums;
}}
.row__desc {{
  margin: .3mm 0 0;
  font-size: 9pt;
  line-height: 1.25;
  color: var(--muted);
}}
.row__desc i {{ color: var(--faint); }}
.row__more {{
  margin: .3mm 0 0;
  font-size: 8pt;
  line-height: 1.25;
  font-style: italic;
  color: var(--faint);
}}

/* Підвал стоїть у нижньому полі, а не в потоці: у потоці він зʼїдав
   останні міліметри другої колонки й зганяв себе самого на третій аркуш.
   Fixed — отже друкується на обох боках. */
/* На звороті позицій менше, ніж на лиці, і однаковий крок лишав би третину
   аркуша порожньою. Тому зворот дихає ширше — це читається задумом, а не
   обривом, і обидва боки заповнені до підвалу. */
.sheet--back .sec {{ margin-bottom: 7mm; }}
.sheet--back .row {{ margin-bottom: 4mm; }}
.sheet--back .sec__note {{ margin-bottom: 4mm; }}

.foot {{
  flex: 0 0 auto;
  margin-top: 4mm;
  padding-top: 2mm;
  border-top: 1px solid var(--line);
  display: flex;
  justify-content: space-between;
  gap: 8mm;
  font-size: 7pt;
  font-style: italic;
  color: var(--faint);
}}
.foot span {{ min-width: 0; }}
</style>
</head>
<body>{sheets}</body>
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
