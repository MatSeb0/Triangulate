"""The sums of an answer: numbers, names and the four operations, each step with its result. Nothing of Python runs here: the text is read
as a tree, and only what is written below is worked out. The values are fractions, so that 100 / 3 * 3 is 100; "about" goes before what is
shown shorter than it is, and before all that comes from a root.

  calc 'price = 540; years = 6; price / years; price / 3'
  calc 'saving = 675 | 500; insurance = 0 | 218; (saving - insurance) * 6.5'      the four combinations
"""

from __future__ import annotations

import ast
import decimal
import itertools
import keyword
import math
import re
import unicodedata
from fractions import Fraction

MOST_STEPS, MOST_CHARS, DEPTH = 40, 1_000, 60
MOST_CASES = 32                       # combinations of the values of names that have several
POWER, BITS = 1_000, 20_000           # the largest exponent; the length of the largest number
WHOLE, SHOWN = 20, 10                 # figures of a result that is shown whole, and of one that is not
HELP = ("Write numbers with a point for decimals and nothing between thousands (1234.5), names of one word, + - * / ** ( ), min(a, b), max(a, b), "
        "round(a, 2), and = to give a name to a result. Separate the steps with ; and write 15% as 0.15. A name with several values, a = 1 | 2, gives the last step for each one. The text cannot begin with a minus: "
        "write (-5) + 3.")
KEYWORD = re.compile(r"(?<!\w)(%s)(?!\w)" % "|".join(keyword.kwlist))         # "yield" and "from" are good names for a person


class Wrong(ValueError):
    """What the person who wrote the sum has to know."""


class Number:
    """A fraction, and whether it is exact."""

    def __init__(self, value: Fraction, exact: bool = True) -> None:
        if max(value.numerator.bit_length(), value.denominator.bit_length()) > BITS:
            raise Wrong("a number is too large or too small")
        self.value, self.exact = value, exact


def _round(number: Number, places: Number | None = None) -> Number:
    places = places.value if places else Fraction(0)
    if places.denominator != 1 or not -12 <= places <= 12:
        raise Wrong("round takes a whole number of decimals, from -12 to 12")
    unit = Fraction(10) ** -int(places)
    size = (abs(number.value) / unit + Fraction(1, 2)) // 1 * unit
    return Number(size if number.value >= 0 else -size, number.exact)


def _power(a: Number, b: Number) -> Number:
    if abs(b.value) > POWER:
        raise Wrong("an exponent is at most %d" % POWER)
    if b.value.denominator == 1:
        if max(a.value.numerator.bit_length(), a.value.denominator.bit_length()) * abs(b.value) > BITS:
            raise Wrong("a number is too large or too small")
        if a.value == 0 and b.value == 0:
            raise Wrong("0 ** 0 has no value")
        return Number(a.value ** int(b.value), a.exact and b.exact)
    if a.value < 0:
        raise Wrong("a negative number has no such root")
    return Number(Fraction(_decimal(a.value) ** _decimal(b.value)), False)


def _decimal(value: Fraction) -> decimal.Decimal:
    return decimal.Decimal(value.numerator) / decimal.Decimal(value.denominator)


FUNCTIONS = {"min": (lambda *given: min(given, key=lambda one: one.value), 2, 50), "max": (lambda *given: max(given, key=lambda one: one.value), 2, 50),
             "round": (_round, 1, 2)}
OPERATIONS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b}


def _value(node: ast.AST, names: dict, source: str, depth: int = 0) -> Number:
    if depth > DEPTH:
        raise Wrong("too many parentheses")
    inside = lambda one: _value(one, names, source, depth + 1)  # noqa: E731
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        written = ast.get_source_segment(source, node).replace("_", "")            # as it was written, and not as a binary fraction
        if re.search(r"[eE][+-]?\d{4}", written):
            raise Wrong("a number is too large or too small")
        return Number(Fraction(written))
    if isinstance(node, ast.Name):
        if node.id not in names:
            raise Wrong("%s has no value yet" % node.id.removesuffix("_"))
        return names[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        of = inside(node.operand)
        return Number(-of.value, of.exact) if isinstance(node.op, ast.USub) else of
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
        return _power(inside(node.left), inside(node.right))
    if isinstance(node, ast.BinOp) and type(node.op) in OPERATIONS:
        a, b = inside(node.left), inside(node.right)
        return Number(OPERATIONS[type(node.op)](a.value, b.value), a.exact and b.exact)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS and not node.keywords:
        work, least, most = FUNCTIONS[node.func.id]
        if not least <= len(node.args) <= most:
            raise Wrong("%s does not take %d values" % (node.func.id, len(node.args)))
        return work(*map(inside, node.args))
    raise Wrong("this cannot be worked out")


def _shown(number: Number) -> str:
    """The value whole when it ends within WHOLE figures; if not, its first SHOWN, and never fewer than its whole part has."""
    value = number.value
    below, places = value.denominator, 0
    while below % 10 == 0 or below % 5 == 0 or below % 2 == 0:
        below, places = (below // 10 if below % 10 == 0 else below // 5 if below % 5 == 0 else below // 2), places + 1
    if below == 1 and number.exact and places <= WHOLE:
        figures = str(abs(value.numerator) * 10 ** places // value.denominator)
        if len(figures) <= WHOLE:
            whole, rest = (figures[:-places] or "0", figures[-places:].rjust(places, "0")) if places else (figures, "")
            return "-" * (value < 0) + whole + ("." + rest if rest else "")
    whole = len(str(abs(value.numerator) // value.denominator))
    short = decimal.Context(prec=max(SHOWN, whole + 2) if whole <= WHOLE else SHOWN).divide(
        decimal.Decimal(value.numerator), decimal.Decimal(value.denominator)).normalize()
    return "about " + (format(short, "f") if whole <= WHOLE and (not short or abs(short) > decimal.Decimal("1e-9")) else str(short))


def work(text: str) -> str:
    """Each step with its result, or what is wrong with the first one that cannot be worked out. When a name has several values, the result of
    the last step for each combination of them."""
    steps = [step.strip() for step in text.split(";") if step.strip()]
    if not steps or len(steps) > MOST_STEPS or len(text) > MOST_CHARS:
        return "error: from 1 to %d steps, in %d characters at most. %s" % (MOST_STEPS, MOST_CHARS, HELP)
    several = {n: [one.strip() for one in step.partition("=")[2].split("|")] for n, step in enumerate(steps) if "|" in step.partition("=")[2]}
    if not several:
        return _steps(steps)[0]
    if math.prod(map(len, several.values())) > MOST_CASES:
        return "error: %d combinations at most" % MOST_CASES
    out = ["The last step, for each combination:"]
    for chosen in itertools.product(*several.values()):
        case = dict(zip(several, chosen))
        named = ["%s = %s" % (steps[n].partition("=")[0].strip(), one) for n, one in case.items()]
        shown, right = _steps([named[list(case).index(n)] if n in case else step for n, step in enumerate(steps)])
        if not right:
            return "With %s:\n%s" % (", ".join(named), shown)
        out.append("%s: %s" % (", ".join(named), shown.split("\n")[-1]))
    return "\n".join(out)


def _steps(steps: list[str]) -> tuple[str, bool]:
    lines, names = [], {}
    with decimal.localcontext(decimal.Context(prec=34, Emax=99_999, Emin=-99_999)):
        for step in steps:
            named = re.fullmatch(r"([^\W\d]\w{0,59})\s*=\s*(.+)", step, re.DOTALL)
            name, sum_ = named.groups() if named else (None, step)
            try:
                if name:
                    if name in FUNCTIONS or not name.isidentifier():
                        raise Wrong("%s cannot be a name here" % name)
                    name = KEYWORD.sub(r"\1_", unicodedata.normalize("NFKC", name))             # as Python reads the names of a sum
                if re.search(r"\d,\d", sum_):         # max(1,200) would be 200
                    raise Wrong("a comma stands between figures (between two values of an operation, leave a space after it)")
                if "^" in sum_:
                    raise Wrong("a power is written 2 ** 3, and not with ^")
                sum_ = KEYWORD.sub(r"\1_", sum_)
                value = _value(ast.parse(sum_, mode="eval").body, names, sum_)
                shown = _shown(value)
            except Wrong as why:
                return "\n".join([*lines, "error in %s: %s. %s" % (ascii(step)[:120], why, HELP)]), False
            except ZeroDivisionError:
                return "\n".join([*lines, "error in %s: it divides by zero" % ascii(step)[:120]]), False
            except (SyntaxError, TypeError, ValueError, ArithmeticError, RecursionError, MemoryError):
                return "\n".join([*lines, "error in %s: it cannot be read or worked out. %s" % (ascii(step)[:120], HELP)]), False
            if name:
                names[name] = value
            # A number given to a name is its own explanation.
            lines.append("%s = %s" % (step, shown) if not named or not re.fullmatch(r"-?[\d.]+", sum_) else step)
    return "\n".join(lines), True
