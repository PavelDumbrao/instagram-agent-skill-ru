#!/usr/bin/env python3
"""
caption.py - проверка подписи в Instagram и показ того, что видно в ленте
до «... ещё». Русская версия.

Instagram показывает в ленте около 125 знаков подписи, остальное прячет за
нажатием. Почти любая провальная подпись проваливается именно там: крючок
в третьем предложении, первая строка — приветствие или вся подпись
начинается с хэштега. Скрипт рисует видимое окно рамкой, чтобы ты прочитал
его как незнакомец, который листает ленту, и проверяет восемь вещей.

125 знаков — приблизительно. Реальная граница зависит от телефона, размера
шрифта и переносов, поэтому нужен запас, а не подпись, подогнанная ровно под
125. Поменять границу: --truncate.

Запуск
  python3 caption.py caption.txt
  python3 caption.py caption.txt --keywords "договор с клиентом,цены на дизайн"
  pbpaste | python3 caption.py -
  python3 caption.py caption.txt --json
"""

import argparse
import json
import re
import sys
import textwrap

LIMIT = 2200             # жёсткий предел подписи в Instagram.
TRUNCATE = 125           # примерно здесь лента режет до «... ещё».
HASHTAG_LIMIT = 5        # предел Instagram на пост или рилс с 18.12.2025
                         # (было 30). Объявлял аккаунт @Creators: «меньше
                         # (до 5) более точных хэштегов вместо множества общих».

HASHTAG_RE = re.compile(r"(?:^|\s)(#\w+)")
MENTION_RE = re.compile(r"(?:^|\s)(@[\w.]+)")
LINK_RE = re.compile(r"https?://\S+|\bwww\.\S+|\bt\.me/\S+|"
                     r"\b[\w-]+\.(?:com|co|io|net|org|ai|app|ru|рф|me|su|online|pro)/\S*",
                     re.IGNORECASE)
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF☀-➿←-⇿️]")
CONCRETE_RE = re.compile(r"[$€]\s?\d|\b\d[\d\s,.]*|₽|(?<!^)(?<![.!?]\s)\b(?:[A-ZА-ЯЁ][a-zа-яё]{2,}|[A-Z]{2,})\b",
                         re.MULTILINE)

ASKS = [
    (re.compile(r"(?i)\b(?:напиши|пиши|оставь|оставляй|жду)\b[^.!?\n]{0,40}?"
                r"(?:слово|в комментари\w*|в коммент\w*|[\"«][A-ZА-ЯЁ0-9+]{1,}[\"»]|\b[A-ZА-ЯЁ]{2,}\b)"),
     "слово в комментариях"),
    (re.compile(r"(?i)\b(?:в директ|в личк\w|в личные|в лс|в direct)\b"), "написать в директ"),
    (re.compile(r"(?i)\b(?:сохрани|сохраняй|сохраните)\b"), "сохранить"),
    (re.compile(r"(?i)\b(?:поделись|перешли|отправь (?:другу|подруге|тому|коллеге))\b"), "переслать"),
    (re.compile(r"(?i)\b(?:подпишись|подписывайся|подписывайтесь)\b"), "подписаться"),
    (re.compile(r"(?i)\bссылк\w* (?:в шапке|в профиле|в описании профиля|в био)\b"), "ссылка в шапке"),
    (re.compile(r"(?i)\b(?:листай|листайте|свайпай|свайпни)\b"), "листать карусель"),
    (re.compile(r"(?i)\b(?:а ты как|а у тебя|а вы как|какой вариант|что выберешь|расскажи)\b"), "ответить на вопрос"),
]

FILLER_TAGS = {"#viral", "#fyp", "#explore", "#explorepage", "#foryou", "#foryoupage",
               "#trending", "#instagood", "#love", "#follow", "#like4like", "#reels",
               "#reelsinstagram", "#viralreels", "#instadaily",
               "#рек", "#реки", "#рекомендации", "#вреки", "#врек", "#хочуврек",
               "#хочувреки", "#хочувтоп", "#топ", "#тренды", "#тренд", "#рилс",
               "#рилсы", "#инстаграм", "#instagram", "#блог", "#блогер", "#популярное",
               "#лайк", "#подписка", "#взаимныелайки"}


def keyword_re(phrase):
    """Поисковая фраза с учётом падежей: «договор с клиентом» найдёт и
    «в договоре с клиентом». Длинные слова сравниваются по основе."""
    parts = []
    for w in phrase.lower().replace("ё", "е").split():
        body = re.escape(w[:max(4, len(w) - 2)]) + r"\w*" if len(w) > 4 else re.escape(w)
        parts.append(body.replace("е", "[её]"))
    return re.compile(r"(?<!\w)" + r"\s+".join(parts) + r"(?!\w)", re.IGNORECASE)


def visible_window(text, cut):
    """Что показывает лента. Instagram режет посреди слова, и мы тоже."""
    flat = text.strip()
    return flat if len(flat) <= cut else flat[:cut]


def render_box(window, truncated, out=sys.stdout, width=52):
    print("\n  ЧТО ВИДНО В ЛЕНТЕ", file=out)
    print("  +" + "-" * (width + 2) + "+", file=out)
    lines = []
    for raw in window.split("\n"):
        lines.extend(textwrap.wrap(raw, width) or [""])
    for line in lines[:8]:
        print(f"  | {line:<{width}} |", file=out)
    tail = "... ещё" if truncated else "(подпись видна целиком)"
    print("  +" + "-" * (width + 2 - len(tail) - 2) + f" {tail} " + "+", file=out)


def analyse(text, cut=TRUNCATE, keywords=None):
    text = text.rstrip()
    stripped = text.strip()
    chars = len(stripped)
    lines = [l for l in stripped.split("\n")]
    first_line = lines[0].strip() if lines else ""
    tags = HASHTAG_RE.findall(stripped)
    mentions = MENTION_RE.findall(stripped)
    links = LINK_RE.findall(stripped)
    emoji = EMOJI_RE.findall(stripped)
    window = visible_window(stripped, cut)
    truncated = chars > cut
    asks = [name for pattern, name in ASKS if pattern.search(stripped)]
    filler = [t for t in tags if t.lower() in FILLER_TAGS]
    keywords = [k.strip() for k in (keywords or []) if k.strip()]

    checks = []

    def add(name, status, detail):
        checks.append({"check": name, "status": status, "detail": detail})

    add("ДЛИНА", "ОШИБКА" if chars > LIMIT else "ОК",
        f"{chars} / {LIMIT} знаков" + (f", на {chars - LIMIT} больше предела"
                                       if chars > LIMIT else ""))

    if not first_line:
        add("ПЕРВАЯ СТРОКА", "ОШИБКА", "подпись начинается с пустой строки")
    elif first_line.startswith("#") or first_line.startswith("@"):
        add("ПЕРВАЯ СТРОКА", "ОШИБКА",
            "начинается с хэштега или упоминания, а это единственное место, где нужна фраза")
    elif re.match(r"(?i)^\s*(?:привет|всем привет|здравствуйте|добрый (?:день|вечер)|хай)\b", first_line):
        add("ПЕРВАЯ СТРОКА", "ОШИБКА", "начинается с приветствия: самое дорогое место отдано пустоте")
    elif len(first_line) > cut:
        add("ПЕРВАЯ СТРОКА", "ВНИМАНИЕ",
            f"{len(first_line)} знаков, обрежется на {cut} посреди мысли. "
            "Нормально, если обрыв на интриге, плохо, если на придаточном")
    else:
        add("ПЕРВАЯ СТРОКА", "ОК", f"{len(first_line)} знаков, видна целиком")

    found_concrete = CONCRETE_RE.findall(window)
    add("КОНКРЕТНЫЙ КРЮЧОК", "ОК" if found_concrete else "ВНИМАНИЕ",
        f"чисел или имён в видимом окне: {len(found_concrete)}"
        + ("" if found_concrete else " — до нажатия нечего проверить"))

    if len(tags) > HASHTAG_LIMIT:
        add("ХЭШТЕГИ", "ОШИБКА", f"{len(tags)} тегов, больше предела Instagram ({HASHTAG_LIMIT}). "
                                 "Теги после пятого не считаются, а блок выглядит устаревшим")
    elif len(tags) == HASHTAG_LIMIT and filler:
        add("ХЭШТЕГИ", "ВНИМАНИЕ", f"{len(tags)} тегов, это предел, и {len(filler)} из них общие. "
                                   "Потрать пять мест на темы")
    elif filler:
        add("ХЭШТЕГИ", "ВНИМАНИЕ", f"{len(tags)} тегов, {len(filler)} из них общие "
                                   f"({', '.join(filler[:3])}). Они ничего не описывают")
    else:
        add("ХЭШТЕГИ", "ОК", f"тегов: {len(tags)}" + (f": {' '.join(tags)}" if tags else ""))

    if not tags:
        add("МЕСТО ТЕГОВ", "ОК", "тегов нет")
    elif any(re.search(r"(?:^|\s)" + re.escape(t) + r"(?!\w)", window) for t in tags):
        add("МЕСТО ТЕГОВ", "ВНИМАНИЕ", "хэштег попал в видимое окно и съел место в ленте")
    else:
        add("МЕСТО ТЕГОВ", "ОК", "теги ниже обрыва")

    add("ССЫЛКИ", "ВНИМАНИЕ" if links else "ОК",
        f"ссылок в подписи: {len(links)}, а подписи не кликаются. "
        f"Перенеси в шапку профиля или в директ" if links else "мёртвых ссылок в тексте нет")

    if len(asks) == 1:
        add("ОДИН ПРИЗЫВ", "ОК", f"один призыв: {asks[0]}")
    elif not asks:
        add("ОДИН ПРИЗЫВ", "ВНИМАНИЕ", "призыва нет. Реши, зачем этот пост")
    else:
        add("ОДИН ПРИЗЫВ", "ВНИМАНИЕ", f"призывов {len(asks)} ({', '.join(asks)}). "
                                       "Два призыва — то же, что ни одного")

    density = len(emoji) * 100 / max(chars, 1)
    add("ЭМОДЗИ", "ВНИМАНИЕ" if density > 4 else "ОК",
        f"эмодзи: {len(emoji)}, {density:.1f} на 100 знаков"
        + (" — уже украшение, а не пунктуация" if density > 4 else ""))

    if keywords:
        found = [k for k in keywords if keyword_re(k).search(stripped)]
        missing = [k for k in keywords if k not in found]
        in_window = [k for k in found if keyword_re(k).search(window)]
        status = "ОК" if not missing else ("ВНИМАНИЕ" if found else "ОШИБКА")
        add("ПОИСКОВЫЕ ФРАЗЫ", status,
            f"есть {len(found)} из {len(keywords)}"
            + (f", в видимом окне {len(in_window)}" if found else "")
            + (f". Нет: {', '.join(missing)}" if missing else ""))

    fails = sum(1 for c in checks if c["status"] == "ОШИБКА")
    warns = sum(1 for c in checks if c["status"] == "ВНИМАНИЕ")
    verdict = "ИСПРАВИТЬ" if fails else ("ПРОВЕРИТЬ" if warns else "ГОТОВО")

    return {
        "characters": chars, "limit": LIMIT, "truncate_at": cut,
        "visible": window, "truncated": truncated,
        "first_line_chars": len(first_line),
        "hashtags": tags, "mentions": mentions, "links": links,
        "emoji": len(emoji), "asks": asks,
        "checks": checks, "verdict": verdict,
    }


def render(a, out=sys.stdout):
    head = (f"ПРОВЕРКА ПОДПИСИ  ·  {a['characters']} / {a['limit']} знаков  ·  "
            f"хэштегов {len(a['hashtags'])}  ·  призывов {len(a['asks'])}")
    print("\n" + head, file=out)
    print("=" * max(len(head), 62), file=out)
    render_box(a["visible"], a["truncated"], out=out)
    print("", file=out)
    for c in a["checks"]:
        print(f"  {c['status']:<8} {c['check']:<17} {c['detail']}", file=out)
    print("-" * max(len(head), 62), file=out)
    print(f"  ИТОГ  {a['verdict']}\n", file=out)


def main():
    ap = argparse.ArgumentParser(description="Проверка подписи в Instagram.")
    ap.add_argument("input", nargs="?", default="-", help="файл с подписью или - для stdin")
    ap.add_argument("--truncate", type=int, default=TRUNCATE,
                    help=f"сколько знаков видно до «... ещё» (по умолчанию {TRUNCATE})")
    ap.add_argument("--keywords", default="", help="поисковые фразы через запятую")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    raw = sys.stdin.read() if args.input == "-" else open(args.input, encoding="utf-8").read()
    a = analyse(raw, cut=args.truncate, keywords=args.keywords.split(","))
    if args.json:
        print(json.dumps(a, indent=2, ensure_ascii=False))
    else:
        render(a)
    sys.exit(0 if a["verdict"] == "ГОТОВО" else 1)


if __name__ == "__main__":
    main()
