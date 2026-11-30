#!/usr/bin/env python3
"""
hookscore.py - оценка первой фразы рилса по пяти свойствам сильного крючка
и сравнение нескольких вариантов между собой. Русская версия.

Что это: пять локальных эвристик, считаются на твоём компьютере только по
тексту. Они меряют свойства, общие для крючков, которые держат внимание:
длина, которую можно сказать меньше чем за три секунды, конкретика, ставка,
главное слово в начале фразы, а не в конце, и зритель, к которому обращаются.

Чем это НЕ является: предсказателем просмотров. Автор оригинала проверял
английскую версию на 74 настоящих крючках: плохой крючок от нормального она
отличает хорошо (AUC 0,83), а хит автора от его же провала почти никак
(AUC 0,56, где 0,50 — подбрасывание монетки). Русскую версию на корпусе пока
никто не мерил: словари и пороги перенесены и подогнаны под русскую речь.

Используй по назначению: ловить приветствия, разгон, крючки без конкретики
и крючки, которые говорятся пять секунд. Какой из двух нормальных крючков
полетит, текст не скажет: это решают лицо, монтаж, звук и кому Instagram
покажет ролик. Верь графику удержания больше, чем этому скрипту.

Каждая проверка даёт от 0 до 100, больше — лучше.

Запуск
  python3 hookscore.py hooks.txt              # по одному крючку в строке, рейтинг
  python3 hookscore.py --hook "180 000 рублей мне стоил один пункт в договоре."
  pbpaste | python3 hookscore.py -
  python3 hookscore.py hooks.txt --json
"""

import argparse
import json
import re
import statistics
import sys

# Слово: кириллица, латиница, цифры, знаки денег и процента.
WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9$₽€%'’-]+")
NUMBER_RE = re.compile(
    r"[$€]\s?\d[\d\s,]*(?:\.\d+)?"                         # $500, € 20
    r"|\b\d[\d,.]*(?:\s?(?:%|₽|\$|руб\w*|тыс\w*|млн|млрд|к\b|х\b|x\b"
    r"|час\w*|мин\w*|сек\w*|дн\w*|день|недел\w*|месяц\w*|лет|год\w*))?",
    re.IGNORECASE)
# Имя собственное: заглавная буква не в начале фразы (кириллица или латиница).
PROPER_RE = re.compile(r"(?<!^)(?<![.!?]\s)\b(?:[A-ZА-ЯЁ][a-zа-яё]{2,}|[A-Z]{2,}[a-z]*|[А-ЯЁ]{2,})\b")
HASHTAG_RE = re.compile(r"(?:^|\s)#\w+")
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF☀-➿]")

# Сказанные вслух числа так же конкретны, как цифры. Основы слов, чтобы
# ловить падежи: «тридцати», «пятьсот», «тысяч», «миллиона».
# «Один» и «первый» нарочно нет: гораздо чаще это связка, а не количество.
SPOKEN_NUMBER_STEMS = (
    "ноль", "нул", "два", "две", "двух", "три", "трёх", "трех", "четыр", "пят",
    "шест", "сем", "восем", "девят", "десят", "одиннадц", "двенадц", "пятнадц",
    "двадцат", "тридцат", "сорок", "пятьдесят", "шестьдесят", "сто", "двест",
    "трист", "пятьсот", "тысяч", "миллион", "миллиард", "полтор", "половин",
    "вдвое", "втрое", "дважды", "трижды", "десяток", "десятк", "дюжин",
)
MONEY_STEMS = (
    "рубл", "руб", "бакс", "доллар", "евро", "процент", "косар", "штук",
    "лям", "выручк", "прибыл", "зарплат", "аренд", "оборот", "чек", "доход",
)
# Короткие основы, которые иначе ловят лишнее («сто» → «стоп», «сем» → «семья»).
STEM_EXACT = {"сто", "сем", "чек", "руб", "три", "два", "две", "пят"}

# Слова, которые ставят что-то на кон. Фраза без них — утверждение,
# с одним — причина смотреть дальше. Основы, чтобы ловить формы.
STAKES_STEMS = (
    "стоп", "хватит", "никогда", "ошиб", "потер", "проиг", "слил", "слива",
    "стоил", "стоит", "провал", "никто", "нельзя", "бросил", "бросай",
    "уволи", "удали", "удалил", "убил", "убива", "замени", "бесплатн",
    "заплати", "плати", "переплат", "сэконом", "сберег", "запрет", "забан", "бан",
    "худш", "ненави", "впустую", "развод", "обман", "врут", "враньё", "вран",
    "правд", "секрет", "скрыва", "скрыт", "украл", "укради", "кража",
    "вместо", "кроме", "проблем", "риск", "опасн", "пожалел", "жалею",
    "должен", "должна", "уже", "только", "против", "реально", "провалил",
    "зря", "минус", "долг", "штраф", "блок", "отказ", "сгорел", "выгор",
)
STAKES_WORDS = {"не", "нет", "ни", "но", "без", "пока", "до", "vs", "зато", "хотя", "раньше", "теперь"}

# Начала, которые тратят первую секунду впустую.
WEAK_OPENERS = [
    "итак", "так вот", "ну", "короче", "привет", "всем привет", "здравствуйте",
    "ребята", "ребят", "друзья", "дорогие", "сегодня", "в этом", "в сегодняшнем",
    "давайте", "давай", "хочу", "я хочу", "я бы хотел", "один из", "одна из",
    "вы знали", "знаешь", "а вы", "а ты знал", "это", "есть такая", "когда речь",
    "как известно", "слушай", "смотрите что", "всем", "хай", "добрый",
    "в общем", "кстати", "честно говоря", "мы все", "многие",
]

# Повелительные формы, которым место в начале.
IMPERATIVES = {
    "хватит", "стоп", "перестань", "перестаньте", "забирай", "забирайте",
    "укради", "кради", "копируй", "сохрани", "сохраняй", "удали", "удаляй",
    "попробуй", "смотри", "смотрите", "посмотри", "сделай", "напиши", "пиши",
    "используй", "начни", "брось", "никогда", "всегда", "возьми", "проверь",
    "запомни", "повтори", "не", "открой", "поставь", "выкинь", "забудь",
}

DEALBREAKERS = [
    (re.compile(r"(?i)^\s*(?:стоп,? не листай|не листай|не пролистывай|подожди,? не листай|остановись)"),
     "Начинается с «не листай». Просьба о внимании доказывает, что ты его не заработал."),
    (re.compile(r"(?i)\b(?:в (?:этом|сегодняшнем) (?:видео|ролике|рилсе)|сегодня я (?:расскажу|покажу)|"
                r"сейчас я (?:расскажу|покажу)|я (?:вам |тебе )?(?:расскажу|покажу),? как)\b"),
     "Разгон «в этом видео я покажу». Удали и начни сразу с результата."),
    (re.compile(r"(?i)^\s*(?:привет|всем привет|здравствуйте|добрый (?:день|вечер)|хай|ребят[аы]?,|друзья,)"),
     "Приветствие. В ленту никто не пришёл за приветствием."),
    (HASHTAG_RE,
     "Хэштег в крючке. Хэштегам место внизу подписи, если вообще где-то."),
    (EMOJI_RE,
     "Эмодзи в крючке. В надписи размера крючка есть место либо для слов, либо для эмодзи, не для того и другого."),
]


def clamp(n):
    return max(0.0, min(100.0, n))


def words(text):
    # «18 000» и «18,000» говорятся одним числом, поэтому и здесь это одно слово.
    text = re.sub(r"(?<=\d)[\s  ,](?=\d{3}\b)", "", text)
    return WORD_RE.findall(text)


def has_stem(word, stems):
    w = word.lower().replace("ё", "е")
    for s in stems:
        s2 = s.replace("ё", "е")
        if s in STEM_EXACT:
            if w == s2:
                return True
        elif w.startswith(s2):
            return True
    return False


def is_number_word(w):
    return has_stem(w, SPOKEN_NUMBER_STEMS) or has_stem(w, MONEY_STEMS)


def is_stake(w):
    low = w.lower()
    return low in STAKES_WORDS or has_stem(low, STAKES_STEMS)


def check_length(text):
    """Крючок должен сработать раньше, чем двинется палец. Около двух секунд."""
    w = words(text)
    n = len(w)
    secs = n / 2.5                       # ~150 слов в минуту, русская речь
    chars = len(text.strip())
    # В русском нет артиклей, слова длиннее: та же фраза короче по словам.
    if 4 <= n <= 10:
        score = 100.0
    elif n < 4:
        score = clamp(100 - (4 - n) * 22)
    else:
        score = clamp(100 - (n - 10) * 12)
    if chars > 65:                       # две строки крупного текста на экране
        score -= 12
    return clamp(score), f"{n} слов, {chars} знаков, ~{secs:.1f} с вслух (нужно 4–10 слов)"


def check_specificity(text):
    """Одна конкретная вещь лучше трёх абстрактных."""
    nums = [n.strip() for n in NUMBER_RE.findall(text) if n.strip()]
    propers = set(PROPER_RE.findall(text))
    spoken = [x for x in words(text) if not x[0].isdigit() and is_number_word(x)]
    hits = len(nums) + len(propers) + len(spoken)
    score = 15.0 if hits == 0 else clamp(45 + hits * 30)
    found = ", ".join(nums[:2] + sorted(propers)[:2] + [s.lower() for s in spoken[:2]])
    return score, (f"конкретики: {hits}" + (f" ({found})" if found else
                   " — ни числа, ни имени, нечего проверить"))


def check_stakes(text):
    """Напряжение, цена, отрицание. То, что зритель может потерять."""
    markers = sorted({x.lower() for x in words(text) if is_stake(x)})
    if re.search(r"\d[\d\s]*(?:₽|руб|\$)|[$€]\s?\d", text):
        markers.append("цена")
    n = len(markers)
    score = {0: 20.0, 1: 70.0}.get(n, 100.0)
    detail = f"ставок: {n}" + (f" ({', '.join(markers[:4])})" if markers else
                               " — в этой фразе ничего не стоит на кону")
    return clamp(score), detail


def check_frontload(text):
    """Главное слово не может стоять девятым."""
    w = words(text)
    if not w:
        return 0.0, "пусто"
    low = [x.lower() for x in w]
    opener = " ".join(low[:3])
    penalty = 0
    hit_opener = None
    for weak in WEAK_OPENERS:
        if opener == weak or opener.startswith(weak + " ") or low[0] == weak:
            penalty, hit_opener = 30, weak
            break
    payload = None
    for i, token in enumerate(w):
        if (is_stake(token) or is_number_word(token) or token[0].isdigit()
                or token[0] in "$€" or (i and PROPER_RE.fullmatch(token))):
            payload = i
            break
    if payload is None:
        base = 30.0
        where = "во фразе нет ни одного главного слова"
    elif payload <= 3:
        base = 100.0
        where = f"главное слово {payload + 1}-е"
    elif payload <= 6:
        base = 70.0
        where = f"главное слово {payload + 1}-е, можно сдвинуть вперёд"
    else:
        base = 40.0
        where = f"главное слово {payload + 1}-е, слишком поздно"
    detail = where + (f"; слабое начало «{hit_opener}»" if hit_opener else "")
    return clamp(base - penalty), detail


YOU_RE = re.compile(r"(?i)\b(?:ты|тебя|тебе|тобой|твой|твоя|твоё|твое|твои|твоих|твоего|твоей|"
                    r"вы|вас|вам|вами|ваш|ваша|ваше|ваши|ваших|вашего|вашей)\b")
ME_RE = re.compile(r"(?i)\b(?:я|меня|мне|мной|мой|моя|моё|мое|мои|моих|мы|нас|нам|наш|наша|наше|наши)\b")


def check_address(text):
    """Обращено к одному зрителю или висит в воздухе."""
    w = [x.lower() for x in words(text)]
    if YOU_RE.search(text):
        return 100.0, "обращено к зрителю"
    if w and w[0] in IMPERATIVES:
        return 90.0, f"начинается с повелительного «{w[0]}»"
    if ME_RE.search(text):
        return 70.0, "от первого лица, зритель не назван"
    return 35.0, "третье лицо, в комнате никого"


CHECKS = ["ДЛИНА", "КОНКРЕТИКА", "СТАВКА", "НАЧАЛО", "ОБРАЩЕНИЕ"]


def run(text):
    results = {
        "ДЛИНА": check_length(text),
        "КОНКРЕТИКА": check_specificity(text),
        "СТАВКА": check_stakes(text),
        "НАЧАЛО": check_frontload(text),
        "ОБРАЩЕНИЕ": check_address(text),
    }
    flags = [msg for pattern, msg in DEALBREAKERS if pattern.search(text)]
    scores = [results[c][0] for c in CHECKS]
    # Самое слабое свойство тянет крючок вниз, как в detect.py: одного плохого
    # свойства хватает, чтобы палец листал дальше.
    overall = statistics.mean(scores) * 0.6 + min(scores) * 0.4 - len(flags) * 20
    overall = clamp(overall)
    verdict = "СИЛЬНЫЙ" if overall >= 70 and min(scores) >= 55 and not flags else (
        "НОРМ" if overall >= 50 else "СЛАБЫЙ")
    return results, overall, verdict, flags


def bar(score, width=24):
    filled = round(score / 100 * width)
    return "#" * filled + "." * (width - filled)


def render_one(text, results, overall, verdict, flags, out=sys.stdout):
    print("\nОЦЕНКА КРЮЧКА", file=out)
    print("=" * 62, file=out)
    print(f"  «{text.strip()}»\n", file=out)
    for name in CHECKS:
        score, detail = results[name]
        print(f"  {name:<11} {bar(score)} {score:5.1f}", file=out)
        print(f"  {'':<11} {detail}", file=out)
    print("-" * 62, file=out)
    print(f"  {'ИТОГ':<11} {bar(overall)} {overall:5.1f}   {verdict}", file=out)
    for f in flags:
        print(f"\n  СТОП-ФАКТОР  {f}", file=out)
    if verdict != "СИЛЬНЫЙ":
        weakest = min(CHECKS, key=lambda c: results[c][0])
        print(f"\n  Слабее всего: {weakest}. Исправь это и запусти снова.", file=out)
    print("", file=out)


def render_table(rows, out=sys.stdout):
    print("\nРЕЙТИНГ КРЮЧКОВ\n" + "=" * 78, file=out)
    for i, r in enumerate(rows, 1):
        mark = "->" if i == 1 else "  "
        hook = r["hook"] if len(r["hook"]) <= 60 else r["hook"][:57] + "..."
        print(f"{mark} {r['score']:5.1f} {r['verdict']:<8} {hook}", file=out)
        print(f"        слабее всего: {r['weakest']} ({r['checks'][r['weakest']]['score']:.0f})", file=out)
        for f in r["flags"]:
            print(f"        стоп-фактор: {f}", file=out)
    print("\nСнимай первый. Если у первого меньше 50, крючка среди них нет.\n", file=out)


def main():
    ap = argparse.ArgumentParser(description="Оценка крючка рилса по пяти свойствам.")
    ap.add_argument("input", nargs="?", default="-", help="файл, по одному крючку в строке, или -")
    ap.add_argument("--hook", help="оценить один крючок из командной строки")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.hook:
        lines = [args.hook]
    else:
        raw = sys.stdin.read() if args.input == "-" else open(args.input, encoding="utf-8").read()
        lines = [l.strip() for l in raw.splitlines() if l.strip()]
    if not lines:
        print("нечего оценивать", file=sys.stderr)
        sys.exit(2)

    payload = []
    for line in lines:
        results, overall, verdict, flags = run(line)
        payload.append({
            "hook": line,
            "checks": {k: {"score": round(v[0], 1), "detail": v[1]} for k, v in results.items()},
            "weakest": min(CHECKS, key=lambda c: results[c][0]),
            "flags": flags,
            "score": round(overall, 1),
            "verdict": verdict,
        })

    if args.json:
        print(json.dumps(payload if len(payload) > 1 else payload[0], indent=2, ensure_ascii=False))
        return

    if len(payload) == 1:
        results, overall, verdict, flags = run(lines[0])
        render_one(lines[0], results, overall, verdict, flags)
    else:
        render_table(sorted(payload, key=lambda r: -r["score"]))

    sys.exit(0 if max(p["score"] for p in payload) >= 70 else 1)


if __name__ == "__main__":
    main()
