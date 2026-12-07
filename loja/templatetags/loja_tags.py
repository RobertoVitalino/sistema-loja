from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django import template

register = template.Library()


@register.filter
def brl(valor):
    """1234.5 -> '1.234,50' (sem o R$)."""
    try:
        v = Decimal(str(valor if valor not in (None, "") else 0)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return valor
    inteiro, centavos = f"{abs(v):.2f}".split(".")
    grupos = []
    while inteiro:
        grupos.insert(0, inteiro[-3:])
        inteiro = inteiro[:-3]
    return ("-" if v < 0 else "") + ".".join(grupos) + "," + centavos
