#!/usr/bin/env python3
"""
swipe.py - ранжирует собранные рилсы по тому, во сколько раз они обогнали
свой же аккаунт, называет формулу крючка и пишет файл находок (swipe-файл).
Русская версия.

Смысл скрипта в одной поправке: голые просмотры ничего не доказывают.
Аккаунт на 2 000 000 подписчиков с роликом на 400 000 просмотров — тихий
день. Аккаунт на 4 000 подписчиков с роликом на 400 000 что-то нашёл.
Скрипт считает кратность к обычным просмотрам самого аккаунта: только такое
«залетело» говорит о том, что можно повторить.

На вход — файл с табуляцией, который ты заполняешь, пока смотришь ролики,
по рилсу в строке, первая строка — названия колонок (английские или русские):

    account   followers   median   views    hook
    @someone  48000       11000    412000   никто не говорит, что первые 30 провалятся

    аккаунт   подписчики  медиана  просмотры  крючок

`median` — обычные просмотры аккаунта за последнее время, это лучшая база.
Если есть только `followers`, оставь median пустым, скрипт об этом скажет.
`hook` — первая фраза ролика, сказанная или на экране, их словами.

Запуск
  python3 swipe.py captured.tsv
  python3 swipe.py captured.tsv --out ~/.claude/instagram/swipe.md
  python3 swipe.py captured.tsv --json
"""

import argparse
import json
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.join(HERE, "..", "ig-reel", "hooks.json")
WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9$₽%'’-]+")
COLS = {"аккаунт": "account", "автор": "account", "подписчики": "followers",
        "медиана": "median", "просмотры": "views", "крючок": "hook", "хук": "hook"}

try:                                              # по желанию: заодно оценить крючки
    sys.path.insert(0, os.path.join(HERE, "..", "ig-reel"))
    from hookscore import run as score_hook       # noqa: E402
except Exception:                                 # ig-viral скопирован без ig-reel
    score_hook = None


def load_formulas(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception:
        return None
    by_id = {h["id"]: h for h in d["hooks"]}
    order = d.get("classify_order") or sorted(by_id)
    return [(by_id[i]["id"], by_id[i]["name"],
             re.compile(by_id[i]["match"], re.IGNORECASE)) for i in order if i in by_id]


def classify(hook, formulas):
    if not formulas:
        return None, "без формулы"
    for fid, name, pattern in formulas:
        if pattern.search(hook):
            return fid, name
    return None, "без формулы"


def read_rows(path):
    raw = sys.stdin.read() if path == "-" else open(path, encoding="utf-8").read()
    lines = [l for l in raw.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    if not lines:
        return []
    head = [COLS.get(c.strip().lower(), c.strip().lower()) for c in lines[0].split("\t")]
    if "views" in head and "hook" in head:
        cols, body = head, lines[1:]
    else:
        cols, body = ["account", "followers", "views", "hook"], lines
    rows = []
    for line in body:
        cells = line.split("\t")
        if len(cells) < len(cols):
            cells += [""] * (len(cols) - len(cells))
        r = dict(zip(cols, [c.strip() for c in cells]))
        try:
            r["views"] = int(re.sub(r"[^\d]", "", r.get("views", "")) or 0)
        except ValueError:
            continue
        for k in ("followers", "median"):
            digits = re.sub(r"[^\d]", "", r.get(k, "") or "")
            r[k] = int(digits) if digits else None
        if r["views"] and r.get("hook"):
            rows.append(r)
    return rows


def analyse(rows, formulas):
    used_median = any(r.get("median") for r in rows)
    for r in rows:
        base = r.get("median") or r.get("followers") or 0
        r["baseline"] = base
        r["outlier"] = round(r["views"] / base, 2) if base else None
        r["formula_id"], r["formula"] = classify(r["hook"], formulas)
        r["words"] = len(WORD_RE.findall(r["hook"]))
        if score_hook:
            _, overall, verdict, _ = score_hook(r["hook"])
            r["hook_score"], r["hook_verdict"] = round(overall, 1), verdict
        else:
            r["hook_score"], r["hook_verdict"] = None, None
    ranked = sorted(rows, key=lambda r: -(r["outlier"] or 0))
    third = max(1, len(ranked) // 3)
    top, bottom = ranked[:third], ranked[-third:]

    def med(items, key):
        vals = [i[key] for i in items if i.get(key) is not None]
        return round(statistics.median(vals), 1) if vals else None

    counts = {}
    for r in top:
        counts[r["formula"]] = counts.get(r["formula"], 0) + 1
    return {
        "baseline": "медиана аккаунта" if used_median else "число подписчиков",
        "n": len(ranked),
        "accounts": len({r.get("account", "") for r in ranked}),
        "reels": ranked,
        "top_formulas": sorted(counts.items(), key=lambda kv: -kv[1]),
        "top_hook_score": med(top, "hook_score"),
        "bottom_hook_score": med(bottom, "hook_score"),
        "top_words": med(top, "words"),
        "bottom_words": med(bottom, "words"),
        "unclassified": sum(1 for r in ranked if r["formula"] == "без формулы"),
    }


def render(a, out=sys.stdout):
    head = (f"НАХОДКИ  ·  рилсов {a['n']}  ·  аккаунтов {a['accounts']}  ·  "
            f"база: {a['baseline']}")
    print("\n" + head, file=out)
    print("=" * max(len(head), 78), file=out)
    for r in a["reels"]:
        mult = f"{r['outlier']:.1f}x" if r["outlier"] else "   ?"
        score = f"{r['hook_score']:.0f}" if r["hook_score"] is not None else " -"
        fid = f"#{r['formula_id']:<2}" if r["formula_id"] else "-  "
        print(f"  {mult:>7}  крючок {score:>3}  {fid} {r['formula'][:22]:<22} "
              f"{r.get('account', '')[:16]:<16} {r['views']:>9,}".replace(",", " "), file=out)
        print(f"           \"{r['hook'][:96]}\"", file=out)
    print("-" * max(len(head), 78), file=out)
    print("ЧТО РАБОТАЕТ В ЭТОЙ ПОДБОРКЕ", file=out)
    if a["top_formulas"]:
        print("  верхняя треть по кратности:  "
              + ", ".join(f"{n} x{c}" for n, c in a["top_formulas"][:4]), file=out)
    if a["top_hook_score"] is not None:
        print(f"  медианная оценка крючка:     верх {a['top_hook_score']:.0f}  "
              f"против низа {a['bottom_hook_score']:.0f}", file=out)
    print(f"  медианная длина крючка:      верх {a['top_words']} слов  "
          f"против низа {a['bottom_words']} слов", file=out)
    print(f"  без формулы:                 {a['unclassified']} из {a['n']}. Прочитай их руками: "
          "там прячется формула, которой у тебя ещё нет.", file=out)
    print("\n  Подборка руками — улика, а не доказательство. Двенадцать рилсов не показывают "
          "ничего;\n  сорок с шести аккаунтов что-то показывают. Собери больше, прежде чем "
          "верить.\n", file=out)


def to_markdown(a):
    lines = ["# Находки (swipe-файл)", "",
             f"Рилсов: {a['n']}, аккаунтов: {a['accounts']}. "
             f"Порядок по кратности к базе: {a['baseline']}.", ""]
    for r in a["reels"]:
        mult = f"{r['outlier']:.1f}x" if r["outlier"] else "?"
        lines += [f"## {mult}  {r['formula']}  ({r.get('account', '')})",
                  f"- просмотры: {r['views']:,}  база: {r['baseline']:,}".replace(",", " "),
                  f"- оценка крючка: {r['hook_score']}  слов: {r['words']}",
                  f"- крючок: «{r['hook']}»", ""]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description="Рейтинг собранных рилсов по кратности к своему аккаунту.")
    ap.add_argument("input", nargs="?", default="-", help="файл TSV или - для stdin")
    ap.add_argument("--hooks", default=HOOKS, help="путь к ig-reel/hooks.json")
    ap.add_argument("--out", help="ещё записать находки в markdown сюда")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    rows = read_rows(args.input)
    if not rows:
        print("нет пригодных строк. Нужен файл с табуляцией, как минимум просмотры и крючок.",
              file=sys.stderr)
        sys.exit(2)
    formulas = load_formulas(args.hooks)
    a = analyse(rows, formulas)
    if not formulas:
        print("заметка: hooks.json не найден, формулы не названы. Укажи --hooks.", file=sys.stderr)
    if score_hook is None:
        print("заметка: hookscore.py не импортируется, оценки крючков пропущены.", file=sys.stderr)

    if args.json:
        print(json.dumps(a, indent=2, ensure_ascii=False))
    else:
        render(a)
    if args.out:
        path = os.path.expanduser(args.out)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w", encoding="utf-8").write(to_markdown(a))
        print(f"записано в {path}", file=sys.stderr)


if __name__ == "__main__":
    main()
