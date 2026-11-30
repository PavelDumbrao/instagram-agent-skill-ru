#!/usr/bin/env python3
"""
humanize.py - убирает машинный отпечаток из черновика. Русская версия.

Три прохода, в таком порядке:

  1. НЕВИДИМОЕ    удаляет или нормализует символы, которых не бывает на
                  клавиатуре: соединители нулевой ширины, мягкие переносы,
                  BOM, теги Unicode, неразрывные и узкие пробелы. Они
                  переживают копирование и выдают сгенерированный текст
                  механичнее всего.
  2. ТИПОГРАФИКА  длинное тире -> дефис с пробелами (в русском тире бывает
                  нужно по грамматике, поэтому не запятая, как в английской
                  версии), «английские» кавычки -> прямые, многоточие одним
                  знаком -> три точки, маркер списка -> дефис. Ёлочки «»
                  остаются: это обычная русская кавычка.
  3. СЛОВАРЬ      меняет штампы из slop.json на простые слова, сохраняет
                  заглавную букву и не трогает ссылки. Слова с заменой null
                  (род и падеж не угадать) не меняет, а помечает.

Признаки построения (тройки, «это не просто X, а Y», стены хэштегов, тире
в каждом втором предложении) только ПОМЕЧАЮТСЯ и не переписываются:
менять форму предложения — работа для модели или человека, а не регулярки.

Запуск
  python3 humanize.py draft.txt
  python3 humanize.py draft.txt --report
  pbpaste | python3 humanize.py - --report
  python3 humanize.py draft.txt --json
  python3 humanize.py draft.txt -o clean.txt
"""

import argparse
import json
import os
import re
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
LEX = os.path.join(HERE, "slop.json")

URL_RE = re.compile(r"https?://\S+|www\.\S+|\S+@\S+\.\S+|\bt\.me/\S+")
SENT_RE = re.compile(r"[^.!?\n]+[.!?]*")


def load_lexicon(path=LEX):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def term_pattern(find):
    """Слово или фраза из словаря как регулярка: границы по буквам,
    любые пробелы между словами, «ё» совпадает и с «е»."""
    body = re.escape(find).replace(r"\ ", r"\s+")
    body = body.replace("ё", "[её]").replace("Ё", "[ЁЕ]")
    return re.compile(r"(?<!\w)" + body + r"(?!\w)", re.IGNORECASE)


def _cp(spec):
    """'U+200B' -> код;  'U+E0000-U+E007F' -> (начало, конец)."""
    if "-" in spec:
        a, b = spec.split("-")
        return (int(a[2:], 16), int(b[2:], 16))
    return int(spec[2:], 16)


def protect_urls(text):
    """Прячет ссылки за метками, чтобы ни один проход не правил внутри ссылки."""
    found = []

    def stash(m):
        found.append(m.group(0))
        return f"\x00URL{len(found) - 1}\x00"

    return URL_RE.sub(stash, text), found


def restore_urls(text, found):
    for i, url in enumerate(found):
        text = text.replace(f"\x00URL{i}\x00", url)
    return text


def pass_invisible(text, lex):
    """Удаляет невидимые символы или меняет их на пробел. Возвращает (текст, находки)."""
    hits = []
    for entry in lex["invisible"]:
        cp = _cp(entry["cp"])
        if isinstance(cp, tuple):
            pattern = "[" + re.escape(chr(cp[0])) + "-" + re.escape(chr(cp[1])) + "]"
        else:
            pattern = re.escape(chr(cp))
        n = len(re.findall(pattern, text))
        if n:
            hits.append({"name": entry["cp"] + " " + entry["name"], "count": n,
                         "action": "удалить" if entry["action"] == "delete" else "пробел"})
            text = re.sub(pattern, "" if entry["action"] == "delete" else " ", text)
    # Любой оставшийся форматирующий символ (категория Cf) невидим по определению.
    stray = [c for c in text if unicodedata.category(c) == "Cf"]
    if stray:
        hits.append({"name": "другие невидимые символы", "count": len(stray),
                     "action": "удалить"})
        text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    return text, hits


def pass_typographic(text, lex):
    hits = []
    for entry in lex["typographic"]:
        ch = entry["from"]
        n = text.count(ch)
        if not n:
            continue
        hits.append({"name": f"{ch} {entry['name']}", "count": n, "to": entry["to"].strip() or "(пробел)"})
        if ch == "—":
            # «слово — слово» и «слово—слово» становятся «слово - слово».
            text = re.sub(r"[ \t]*—[ \t]*", " - ", text)
            text = re.sub(r"(?m)^ - ", "- ", text)
        elif ch == "–":
            text = re.sub(r"\s*–\s*(?=\d)", "-", text)      # 5–10  -> 5-10
            text = re.sub(r"[ \t]+–[ \t]+", " - ", text)     # вместо тире
            text = text.replace("–", "-")
        else:
            text = text.replace(ch, entry["to"])
    return text, hits


def _match_case(src, repl):
    if not repl:
        return repl
    if src.isupper() and len(src) > 1:
        return repl.upper()
    if src[0].isupper():
        return repl[0].upper() + repl[1:]
    return repl


def pass_lexical(text, lex):
    """Меняет штампы. Сначала длинные, чтобы фразы выигрывали у слов."""
    hits = []
    manual = []
    entries = sorted(lex["phrases"] + lex["words"],
                     key=lambda e: len(e["find"]), reverse=True)
    for entry in entries:
        pattern = term_pattern(entry["find"])
        found = pattern.findall(text)
        if not found:
            continue
        if entry.get("replace") is None:
            manual.append({"find": entry["find"], "count": len(found), "family": entry["family"]})
            continue
        hits.append({"find": entry["find"], "replace": entry["replace"] or "(удалено)",
                     "count": len(found), "family": entry["family"]})
        text = pattern.sub(lambda m: _match_case(m.group(0), entry["replace"]), text)
    # Уборка после удалений. Удалённая вставка оставляет висящую пунктуацию
    # («система. .» или строка, которая теперь начинается с запятой).
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"(?m)^[ \t]*(?:[,.;:!?]+[ \t]*)+", "", text)
    text = re.sub(r"(?m)^[ \t](?=\S)", "", text)
    text = re.sub(r"[ \t]+([,.;:!?])", r"\1", text)
    text = re.sub(r",\s*([,.;:!?])", r"\1", text)
    text = text.replace("...", "\x00ELL\x00")          # настоящие многоточия не трогаем
    text = re.sub(r"\.\s*\.+", ".", text)
    text = re.sub(r"([!?])\s*\.", r"\1", text)
    text = text.replace("\x00ELL\x00", "...")
    text = re.sub(r"(?m)^[ \t]+$", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text, hits, manual


def scan_structures(text, lex):
    flags = []
    for s in lex["structures"]:
        try:
            pattern = re.compile(s["regex"], re.MULTILINE)
        except re.error:
            continue
        found = pattern.findall(text)
        if found:
            flags.append({"name": s["name"], "count": len(found), "fix": s["fix"]})
    sents = [s for s in SENT_RE.findall(text) if len(s.split()) > 2]
    # Тире в русском законно, но модель ставит его почти в каждое предложение.
    dashes = len(re.findall(r"\s[—–-]\s", text))
    if len(sents) >= 4 and dashes / len(sents) > 0.5:
        flags.append({
            "name": f"Тире почти в каждом предложении ({dashes} на {len(sents)})",
            "count": dashes,
            "fix": "Оставь тире там, где без него нельзя. Остальное — точка или запятая.",
        })
    # Одинаковая длина предложений — тоже признак построения.
    lens = [len(s.split()) for s in sents]
    if len(lens) >= 4:
        mean = sum(lens) / len(lens)
        var = sum((n - mean) ** 2 for n in lens) / len(lens)
        cv = (var ** 0.5) / mean if mean else 0
        if cv < 0.35:
            flags.append({
                "name": f"Предложения одной длины (разброс {cv:.2f})",
                "count": len(lens),
                "fix": "Разрежь одно предложение пополам. Другое растяни. Машина пишет ровно.",
            })
    return flags


def restore_capitals(original, text):
    """Удалённое начало фразы оставляет следующее слово со строчной буквы.

    Чиним только у тех, кто сам пишет предложения с заглавной: намеренно
    строчный стиль — это стиль, а не артефакт.
    """
    starts = re.findall(r"(?:^|[.!?]\s+|\n)\s*([A-Za-zА-Яа-яЁё])", original)
    if not starts or sum(1 for c in starts if c.isupper()) * 2 < len(starts):
        return text
    return re.sub(r"(?:^|(?<=[.!?] )|(?<=[.!?]\n)|(?<=\n))\s*([a-zа-яё])",
                  lambda m: m.group(0)[:-1] + m.group(1).upper(), text)


def humanize(text, lex):
    raw_for_case = text
    text, urls = protect_urls(text)
    text, inv = pass_invisible(text, lex)
    text, typo = pass_typographic(text, lex)
    text, lexi, manual = pass_lexical(text, lex)
    text = restore_capitals(raw_for_case, text)
    text = restore_urls(text, urls)
    return text.strip() + "\n", {
        "invisible": inv,
        "typographic": typo,
        "lexical": lexi,
        "manual": manual,
        "structures": scan_structures(text, lex),
    }


def render_report(report, out=sys.stderr):
    def head(title):
        print(f"\n{title}\n" + "-" * len(title), file=out)

    total = sum(h["count"] for h in report["invisible"]) \
        + sum(h["count"] for h in report["typographic"]) \
        + sum(h["count"] for h in report["lexical"])

    head("ОТЧЁТ ОЧИСТКИ")
    print(f"убрано машинных следов: {total}; "
          f"на ручную правку: {len(report['manual'])} слов и {len(report['structures'])} построений",
          file=out)

    if report["invisible"]:
        head("1. НЕВИДИМЫЕ СИМВОЛЫ")
        for h in report["invisible"]:
            print(f"  {h['count']:>3}x  {h['name']}  -> {h['action']}", file=out)
    if report["typographic"]:
        head("2. ТИПОГРАФИКА")
        for h in report["typographic"]:
            print(f"  {h['count']:>3}x  {h['name']}  -> {h['to']}", file=out)
    if report["lexical"]:
        head("3. ШТАМПЫ (заменены)")
        for h in report["lexical"]:
            print(f"  {h['count']:>3}x  {h['find']}  -> {h['replace']}   [{h['family']}]", file=out)
    if report["manual"]:
        head("4. ШТАМПЫ (замени сам: род и падеж не угадать)")
        for h in report["manual"]:
            print(f"  {h['count']:>3}x  {h['find']}   [{h['family']}]", file=out)
    if report["structures"]:
        head("5. ПОСТРОЕНИЯ (не правятся автоматически, перепиши сам)")
        for h in report["structures"]:
            print(f"  {h['count']:>3}x  {h['name']}\n        {h['fix']}", file=out)
    if not any(report.values()):
        head("ЧИСТО")
        print("  Убирать нечего.", file=out)
    print("", file=out)


def main():
    ap = argparse.ArgumentParser(description="Убрать машинный отпечаток из черновика.")
    ap.add_argument("input", nargs="?", default="-", help="файл или - для stdin")
    ap.add_argument("-o", "--out", help="записать очищенный текст сюда, а не в stdout")
    ap.add_argument("--report", action="store_true", help="показать, что изменилось (в stderr)")
    ap.add_argument("--json", action="store_true", help="вывести {text, report} в JSON")
    ap.add_argument("--lexicon", default=LEX, help="путь к slop.json")
    args = ap.parse_args()

    raw = sys.stdin.read() if args.input == "-" else open(args.input, encoding="utf-8").read()
    lex = load_lexicon(args.lexicon)
    clean, report = humanize(raw, lex)

    if args.json:
        print(json.dumps({"text": clean, "report": report}, indent=2, ensure_ascii=False))
        return
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(clean)
        print(f"записано в {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(clean)
    if args.report:
        render_report(report)


if __name__ == "__main__":
    main()
