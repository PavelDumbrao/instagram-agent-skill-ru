#!/usr/bin/env python3
"""
detect.py - пять проверок, которые оценивают, насколько текст похож на
машинный. Русская версия.

Что это: пять локальных эвристик по тем же сигналам, на которые смотрят
публичные детекторы ИИ: разброс длины предложений, конкретика, штампы,
типографский отпечаток и живой голос. Всё считается на твоём компьютере
только по тексту, ничего никуда не отправляется.

Чем это НЕ является: GPTZero, Originality, Copyleaks, Winston, Turnitin или
«Антиплагиат». Их API не вызываются, их вердикт не обещается. Проверки ловят
то же, на что смотрят все они, поэтому исправление обычно двигает и их цифры.
Больше этого утверждать честно нельзя.

В русском нет английских сокращений (it's, don't), поэтому вместо них голос
меряется разговорными частицами и словами: ну, же, ведь, вот, прям, кстати.

Каждая проверка даёт ЧЕЛОВЕЧНОСТЬ от 0 до 100, больше — лучше.

Запуск
  python3 detect.py draft.txt
  pbpaste | python3 detect.py -
  python3 detect.py draft.txt --json
  python3 detect.py before.txt after.txt      # сравнить два варианта
"""

import argparse
import json
import os
import re
import statistics
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
LEX = os.path.join(HERE, "slop.json")

SENT_RE = re.compile(r"[^.!?\n]+[.!?]*")
WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё']+")
# Разговорные частицы и слова: в живой речи они есть, в машинном тексте их нет.
COLLOQUIAL = re.compile(
    r"(?i)(?<!\w)(?:ну|же|ведь|вот|прям|прямо|кстати|короче|типа|вообще|реально|"
    r"честно|блин|щас|чё|ага|ок|окей|давай|слушай|смотри|кароч|норм|ладно|"
    r"даже|аж|ещё|еще|уж)(?!\w)|-то(?!\w)|-ка(?!\w)")
PRONOUNS = re.compile(
    r"(?i)(?<!\w)(?:я|меня|мне|мной|мой|моя|моё|мое|мои|моих|мы|нас|нам|нами|наш|наша|наше|наши|"
    r"ты|тебя|тебе|тобой|твой|твоя|твоё|твое|твои|вы|вас|вам|вами|ваш|ваша|ваше|ваши)(?!\w)")
NUMBERS = re.compile(r"\b\d[\d\s,.]*%?|[$€₽]\s?\d|\d\s?₽")
PROPER = re.compile(r"(?<![.!?]\s)(?<!^)\b(?:[A-ZА-ЯЁ][a-zа-яё]{2,}|[A-Z]{2,}|[А-ЯЁ]{2,})\b", re.MULTILINE)
# Числа, сказанные словами, так же конкретны, как цифры.
SPOKEN_NUMBERS = re.compile(
    r"(?i)(?<!\w)(?:два|две|три|четыре|пять|шесть|семь|восемь|девять|десять|\w+надцать|"
    r"двадцать|тридцать|сорок|пятьдесят|сто|двести|триста|пятьсот|тысяч\w*|миллион\w*|"
    r"полтора|полторы|вдвое|втрое|дважды|трижды)(?!\w)")


def clamp(n):
    return max(0.0, min(100.0, n))


def scale(value, human, machine):
    """Переводит значение в 0–100, где `human` -> 100, `machine` -> 0."""
    if human == machine:
        return 50.0
    return clamp((value - machine) / (human - machine) * 100)


def sentences(text):
    return [s.strip() for s in SENT_RE.findall(text) if len(s.split()) > 2]


def words(text):
    return WORD_RE.findall(text)


def term_pattern(find):
    body = re.escape(find).replace(r"\ ", r"\s+").replace("ё", "[её]")
    return re.compile(r"(?<!\w)" + body + r"(?!\w)", re.IGNORECASE)


def check_burstiness(text):
    """Люди сильно меняют длину предложений. Модели пишут ровно."""
    lens = [len(s.split()) for s in sentences(text)]
    if len(lens) < 4:
        return 50.0, "слишком коротко для оценки"
    mean = statistics.mean(lens)
    cv = statistics.pstdev(lens) / mean if mean else 0
    score = scale(cv, human=0.60, machine=0.20)   # подогнано вручную под русский, корпусом не мерилось
    return score, f"разброс {cv:.2f} на {len(lens)} предложениях (нужно 0,5+)"


def check_specificity(text):
    """Числа, имена, конкретные вещи. Штампы абстрактны."""
    w = words(text)
    if len(w) < 25:
        return 50.0, "слишком коротко для оценки"
    per100 = 100 / len(w)
    hits = (len(NUMBERS.findall(text)) + len(SPOKEN_NUMBERS.findall(text))
            + len(set(PROPER.findall(text))))
    density = hits * per100
    score = scale(density, human=6.0, machine=0.5)
    return score, f"конкретики: {hits}, {density:.1f} на 100 слов (нужно 4+)"


def check_slop(text, lex):
    """Плотность штампов по словарю."""
    w = words(text)
    if not w:
        return 50.0, "пусто"
    hits, found = 0, []
    for entry in lex["words"] + lex["phrases"]:
        n = len(term_pattern(entry["find"]).findall(text))
        if n:
            hits += n
            found.append(entry["find"])
    density = hits * 100 / len(w)
    score = scale(density, human=0.0, machine=4.0)
    detail = f"штампов: {hits}, {density:.1f} на 100 слов"
    if found:
        detail += " (" + ", ".join(sorted(found)[:4]) + (", ..." if len(found) > 4 else "") + ")"
    return score, detail


def check_fingerprint(text):
    """Символы, которых не даёт клавиатура телефона."""
    invisible = sum(1 for c in text if unicodedata.category(c) == "Cf")
    em = text.count("—")
    curly = sum(text.count(c) for c in "‘’“”„")
    ellip = text.count("…")
    nbsp = sum(text.count(c) for c in "    ")
    # Длинное тире в русском бывает нужно по правилам, поэтому весит меньше,
    # чем в английской версии. Ёлочки «» не считаются вовсе.
    total = invisible * 4 + em * 1 + curly + ellip + nbsp
    per1k = total * 1000 / max(len(text), 1)
    score = scale(per1k, human=0.0, machine=12.0)
    detail = (f"невидимых {invisible}, длинных тире {em}, английских кавычек {curly}, "
              f"многоточий одним знаком {ellip}, неразрывных пробелов {nbsp}")
    return score, detail


def check_voice(text, lex):
    """Разговорные слова, лицо и построения, к которым тянется модель."""
    w = words(text)
    if len(w) < 25:
        return 50.0, "слишком коротко для оценки"
    per100 = 100 / len(w)
    colloquial = len(COLLOQUIAL.findall(text)) * per100
    person = len(PRONOUNS.findall(text)) * per100
    tells = 0
    names = []
    for s in lex["structures"]:
        try:
            n = len(re.compile(s["regex"], re.MULTILINE).findall(text))
        except re.error:
            continue
        if n:
            tells += n
            names.append(s["id"])
    bullets = [len(b.split()) for b in re.findall(r"(?m)^\s*[-*•]\s+(.+)$", text)]
    uniform = (len(bullets) >= 3 and statistics.pstdev(bullets) < 1.6)
    score = (scale(colloquial, human=3.0, machine=0.0) * 0.35
             + scale(person, human=8.0, machine=1.0) * 0.35
             + clamp(100 - tells * 22) * 0.30)
    if uniform:
        score -= 12
        names.append("uniform-bullets")
    detail = (f"{colloquial:.1f} разговорных слов, {person:.1f} личных местоимений "
              f"на 100 слов, построений: {tells}")
    if names:
        detail += " [" + ", ".join(names[:4]) + "]"
    return clamp(score), detail


CHECKS = ["РИТМ", "КОНКРЕТИКА", "ШТАМПЫ", "ОТПЕЧАТОК", "ГОЛОС"]


def run(text, lex):
    results = {
        "РИТМ": check_burstiness(text),
        "КОНКРЕТИКА": check_specificity(text),
        "ШТАМПЫ": check_slop(text, lex),
        "ОТПЕЧАТОК": check_fingerprint(text),
        "ГОЛОС": check_voice(text, lex),
    }
    scores = [results[c][0] for c in CHECKS]
    # Самая слабая проверка тянет вердикт вниз: детектору хватает одного сигнала.
    overall = statistics.mean(scores) * 0.6 + min(scores) * 0.4
    verdict = "ПРОШЁЛ" if overall >= 70 and min(scores) >= 55 else (
        "ПРОВЕРЬ" if overall >= 50 else "ПОХОЖ НА ИИ")
    return results, overall, verdict


def bar(score, width=24):
    filled = round(score / 100 * width)
    return "#" * filled + "." * (width - filled)


def render(results, overall, verdict, label=None, out=sys.stdout):
    title = "ПРОВЕРКА НА ИИ" + (f"  -  {label}" if label else "")
    print("\n" + title, file=out)
    print("=" * max(len(title), 62), file=out)
    for name in CHECKS:
        score, detail = results[name]
        print(f"  {name:<12} {bar(score)} {score:5.1f}", file=out)
        print(f"  {'':<12} {detail}", file=out)
    print("-" * 62, file=out)
    print(f"  {'ЧЕЛОВЕЧНОСТЬ':<12} {bar(overall)} {overall:5.1f}   {verdict}", file=out)
    if verdict != "ПРОШЁЛ":
        weakest = min(CHECKS, key=lambda c: results[c][0])
        print(f"\n  Слабее всего: {weakest}. Начни с этого.", file=out)
    print("", file=out)


def main():
    ap = argparse.ArgumentParser(description="Насколько текст похож на машинный.")
    ap.add_argument("input", nargs="?", default="-", help="файл или - для stdin")
    ap.add_argument("compare", nargs="?", help="второй файл, чтобы показать до и после")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--lexicon", default=LEX)
    args = ap.parse_args()

    lex = json.load(open(args.lexicon, encoding="utf-8"))
    read = lambda p: sys.stdin.read() if p == "-" else open(p, encoding="utf-8").read()

    targets = [(args.input, read(args.input))]
    if args.compare:
        targets.append((args.compare, read(args.compare)))

    payload = []
    for name, text in targets:
        results, overall, verdict = run(text, lex)
        payload.append({
            "source": name,
            "checks": {k: {"score": round(v[0], 1), "detail": v[1]} for k, v in results.items()},
            "human_score": round(overall, 1),
            "verdict": verdict,
        })

    if args.json:
        print(json.dumps(payload if args.compare else payload[0], indent=2, ensure_ascii=False))
        return

    for (name, text), p in zip(targets, payload):
        results, overall, verdict = run(text, lex)
        render(results, overall, verdict, label=os.path.basename(name) if args.compare else None)
    if args.compare:
        a, b = payload
        delta = b["human_score"] - a["human_score"]
        print(f"  {a['human_score']:.1f} {a['verdict']}  ->  "
              f"{b['human_score']:.1f} {b['verdict']}   ({delta:+.1f})\n")

    sys.exit(0 if payload[-1]["verdict"] == "ПРОШЁЛ" else 1)


if __name__ == "__main__":
    main()
