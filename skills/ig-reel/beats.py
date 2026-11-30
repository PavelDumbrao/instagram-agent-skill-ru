#!/usr/bin/env python3
"""
beats.py - превращает сценарий рилса в раскадровку по времени до съёмки.
Русская версия.

Считает, сколько секунд говорится каждая строка, складывает в таймкоды и
отмечает четыре вещи, которые убивают рилс на монтаже: крючок дольше трёх
секунд, кусок, на котором зритель успеет уйти, несколько строк подряд без
конкретики и концовку, которая не возвращает к первой фразе.

Время — оценка по числу слов и темпу речи. Для плана монтажа хватает, запись
не заменяет. По умолчанию 150 слов в минуту: так говорит большинство на
русском в рилсах (русские слова длиннее английских, поэтому темп в словах ниже).
Засеки себя один раз и поставь свой темп через --wpm, обычно 130–180.

Запуск
  python3 beats.py script.txt
  python3 beats.py script.txt --target 30
  python3 beats.py script.txt --wpm 170 --target 45
  pbpaste | python3 beats.py -
  python3 beats.py script.txt --json
"""

import argparse
import json
import re
import sys

WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9$₽€%'’-]+")
SENT_RE = re.compile(r"[^.!?]+[.!?]*")
CONCRETE_RE = re.compile(
    r"[$€]\s?\d|\b\d[\d,.]*|(?<!^)(?<![.!?]\s)\b(?:[A-ZА-ЯЁ][a-zа-яё]{2,}|[A-Z]{2,})\b|₽",
    re.MULTILINE)
SPOKEN_NUM_RE = re.compile(
    r"(?i)\b(?:ноль|два|две|три|четыре|пять|шесть|семь|восемь|девять|десять|"
    r"\w*надцать|двадцать|тридцать|сорок|пятьдесят|шестьдесят|сто|двести|триста|"
    r"пятьсот|тысяч\w*|миллион\w*|миллиард\w*|полтор\w*|рубл\w*|процент\w*)\b")
STOPWORDS = {
    "и", "а", "но", "или", "если", "в", "во", "на", "по", "с", "со", "к", "ко",
    "у", "о", "об", "от", "до", "за", "из", "для", "про", "что", "это", "этот",
    "эта", "то", "так", "как", "не", "ни", "да", "нет", "же", "ли", "бы", "вот",
    "ну", "я", "мне", "меня", "мы", "нас", "ты", "тебе", "тебя", "вы", "вам",
    "вас", "он", "она", "они", "оно", "его", "её", "их", "мой", "моя", "твой",
    "был", "была", "было", "были", "есть", "будет", "уже", "ещё", "еще", "все",
    "всё", "один", "одна", "одно", "тут", "там", "просто", "очень",
}

HOOK_WINDOW = 3.0        # секунды. Дальше палец уже всё решил.
MAX_BEAT = 4.0           # секунды на одной мысли без смены картинки.
ABSTRACT_RUN = 3         # кусков подряд без единой проверяемой вещи.


def words(text):
    # «18 000» говорится одним числом, поэтому и здесь это одно слово.
    return WORD_RE.findall(re.sub(r"(?<=\d)[\s  ,](?=\d{3}\b)", "", text))


def stem(w):
    """Грубая основа: русские слова меняют окончания, а повтор всё равно повтор."""
    w = w.lower().replace("ё", "е")
    return w[:5] if len(w) > 5 and not w[0].isdigit() else w


def pretty(token):
    """Вернуть пробел между разрядами для показа."""
    return re.sub(r"(\d)(?=(\d{3})+$)", r"\1 ", token)


def tc(seconds):
    m, s = divmod(seconds, 60)
    return f"{int(m)}:{s:04.1f}"


def concrete_count(text):
    return len(CONCRETE_RE.findall(text)) + len(SPOKEN_NUM_RE.findall(text))


def split_beats(raw, wps):
    """Одна строка — один кусок, если строка не слишком длинная для одного."""
    beats = []
    for line in [l.strip() for l in raw.splitlines()]:
        if not line:
            continue
        if len(words(line)) / wps <= MAX_BEAT * 1.5:
            beats.append(line)
            continue
        # Длинный абзац: режем по концам предложений, чтобы время что-то
        # значило.
        parts = [p.strip() for p in SENT_RE.findall(line) if p.strip()]
        buf = ""
        for part in parts:
            candidate = (buf + " " + part).strip()
            if buf and len(words(candidate)) / wps > MAX_BEAT:
                beats.append(buf)
                buf = part
            else:
                buf = candidate
        if buf:
            beats.append(buf)
    return beats


def analyse(raw, wpm=150, target=None):
    wps = wpm / 60.0
    beats = split_beats(raw, wps)
    if not beats:
        return None

    rows, clock = [], 0.0
    for i, text in enumerate(beats):
        n = len(words(text))
        dur = n / wps
        rows.append({
            "n": i + 1,
            "start": round(clock, 2),
            "dur": round(dur, 2),
            "words": n,
            "text": text,
            "concrete": concrete_count(text),
            "label": "",
            "flags": [],
        })
        clock += dur
    total = clock

    for r in rows:
        if r["n"] == 1 or r["start"] + r["dur"] <= HOOK_WINDOW:
            r["label"] = "КРЮЧОК"
    rows[-1]["label"] = "ПРИЗЫВ" if rows[-1]["label"] != "КРЮЧОК" else "КРЮЧОК/ПРИЗЫВ"
    half = total / 2
    for r in rows:
        if not r["label"] and r["start"] <= half < r["start"] + r["dur"]:
            r["label"] = "СЕРЕДИНА"

    notes = []
    if rows[0]["dur"] > HOOK_WINDOW:
        rows[0]["flags"].append(f"крючок идёт {rows[0]['dur']:.1f} с, дольше {HOOK_WINDOW:.0f} с")
        notes.append(f"Первый кусок говорится {rows[0]['dur']:.1f} с. Сократи до "
                     f"{int(HOOK_WINDOW * wps)} слов или меньше, иначе крючок прозвучит "
                     "после того, как зритель уже решил листать.")
    if rows[0]["concrete"] == 0:
        notes.append("В первом куске нет ни числа, ни имени. Крючки, в которых нечего "
                     "проверить, и пролистывают.")

    for r in rows:
        if r["dur"] > MAX_BEAT:
            r["flags"].append(f"{r['dur']:.1f} с на одном куске")
    long_beats = [r["n"] for r in rows if r["dur"] > MAX_BEAT]
    if long_beats:
        notes.append(f"Куски {', '.join(map(str, long_beats))} дольше {MAX_BEAT:.0f} с. "
                     "Раздели строку или смени картинку внутри неё. "
                     "Неподвижный кадр — место, где уходят.")

    run, start = 0, None
    for r in rows:
        if r["concrete"] == 0:
            run += 1
            start = start if start is not None else r["n"]
            if run == ABSTRACT_RUN:
                notes.append(f"Куски {start}–{r['n']} без конкретики. "
                             "Поставь в один из них число, имя или цену.")
        else:
            run, start = 0, None

    # Возвращает ли последняя строка к первой?
    first = {stem(w): w for w in words(rows[0]["text"]) if w.lower() not in STOPWORDS}
    last = {stem(w) for w in words(rows[-1]["text"]) if w.lower() not in STOPWORDS}
    loop = sorted(pretty(first[s]) for s in set(first) & last)
    if loop:
        notes.append(f"Петля есть: последний кусок повторяет «{', '.join(loop[:3])}» из крючка. "
                     "Повторные просмотры — бесплатный охват.")
    else:
        notes.append("Петли нет. Последний кусок не повторяет ни слова из крючка, ролик "
                     "заканчивается плоско. Повтор одного слова из первой фразы — самый "
                     "дешёвый повторный просмотр.")

    if target:
        delta = total - target
        if abs(delta) <= target * 0.1:
            notes.append(f"Длина в цели ({total:.1f} с при цели {target:g} с).")
        elif delta > 0:
            notes.append(f"На {delta:.1f} с длиннее цели. Убери примерно {int(delta * wps)} слов.")
        else:
            notes.append(f"На {-delta:.1f} с короче цели. Добавь {int(-delta * wps)} слов "
                         "или снимай короче. Короче обычно правильно.")

    return {
        "wpm": wpm, "target": target,
        "total_seconds": round(total, 2),
        "total_words": sum(r["words"] for r in rows),
        "beats": rows,
        "notes": notes,
    }


def render(a, out=sys.stdout):
    head = (f"РАСКАДРОВКА  ·  {a['total_words']} слов  ·  ~{a['total_seconds']:.1f} с "
            f"при {a['wpm']:g} сл/мин" + (f"  ·  цель {a['target']:g} с" if a["target"] else ""))
    print("\n" + head, file=out)
    print("=" * max(len(head), 72), file=out)
    for r in a["beats"]:
        label = f"{r['label']:<9}" if r["label"] else " " * 9
        print(f"  {tc(r['start'])}  {r['dur']:4.1f}с  {label}{r['text']}", file=out)
        for f in r["flags"]:
            print(f"  {'':>6}  {'':>5}  {'':<9}^ {f}", file=out)
    print("-" * max(len(head), 72), file=out)
    for n in a["notes"]:
        print(f"  - {n}", file=out)
    print("", file=out)


def main():
    ap = argparse.ArgumentParser(description="Раскадровка сценария рилса по времени.")
    ap.add_argument("input", nargs="?", default="-", help="файл сценария или - для stdin")
    ap.add_argument("--wpm", type=float, default=150, help="темп речи, слов в минуту (по умолчанию 150)")
    ap.add_argument("--target", type=float, help="целевая длина в секундах")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    raw = sys.stdin.read() if args.input == "-" else open(args.input, encoding="utf-8").read()
    a = analyse(raw, wpm=args.wpm, target=args.target)
    if not a:
        print("пустой сценарий", file=sys.stderr)
        sys.exit(2)
    if args.json:
        print(json.dumps(a, indent=2, ensure_ascii=False))
    else:
        render(a)
    sys.exit(0)


if __name__ == "__main__":
    main()
