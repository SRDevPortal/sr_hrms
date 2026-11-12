"""Deterministic calculations shared by optional policies and their tests.

No database access; amounts are rounded only at the stated policy boundary.
"""
import calendar
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP, ROUND_FLOOR, ROUND_CEILING


def number(value):
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError('A finite number is required.')
    return result


def month_shift(day, months):
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def probation_credit(start, end, transition, probation_rate, confirmed_rate, partial='Prorate', transition_mode='Daily Proration'):
    """Credit one calendar month, inclusive employment dates and transition date.

    Transition is the first confirmed day. Full Month credits a partial employment
    month; Skip credits only full employment months. Rate selection is independent.
    """
    if start > end or (start.year, start.month) != (end.year, end.month):
        raise ValueError('Credit interval must be within one month.')
    days = calendar.monthrange(start.year, start.month)[1]
    first, last = start.replace(day=1), start.replace(day=days)
    if partial == 'Skip' and (start != first or end != last):
        return Decimal('0')
    if partial == 'Full Month':
        start, end = first, last
    elif partial not in ('Skip', 'Prorate'):
        raise ValueError('Invalid partial month treatment.')
    if transition_mode == 'Next Month' and transition and transition.day != 1:
        transition = month_shift(transition.replace(day=1), 1)
    elif transition_mode not in ('Next Month', 'Daily Proration'):
        raise ValueError('Invalid transition treatment.')
    rates = [number(probation_rate), number(confirmed_rate)]
    if min(rates) < 0:
        raise ValueError('Leave rates cannot be negative.')
    result = Decimal('0')
    day = start
    while day <= end:
        result += rates[int(bool(transition and day >= transition))] / days
        day += timedelta(days=1)
    return result.quantize(Decimal('.01'), rounding=ROUND_HALF_UP)


def payable_ot(minutes, minimum=0, maximum=0, increment=1, rounding='Down'):
    minutes, minimum, maximum, increment = map(number, (minutes, minimum, maximum, increment))
    if min(minutes, minimum, maximum) < 0 or increment <= 0:
        raise ValueError('Invalid overtime limits.')
    modes = {'Down': ROUND_FLOOR, 'Nearest': ROUND_HALF_UP, 'Up': ROUND_CEILING}
    if rounding not in modes:
        raise ValueError('Invalid overtime rounding.')
    if minutes < minimum:
        return Decimal('0')
    result = (minutes / increment).to_integral_value(rounding=modes[rounding]) * increment
    if maximum:
        result = min(result, maximum)
    return result / 60


def ed_allowance(requested, used_count, used_minutes, max_count, max_minutes, per_request):
    requested, used_minutes, max_minutes, per_request = map(number, (requested, used_minutes, max_minutes, per_request))
    return (0 < requested <= per_request and used_count < max_count
            and used_minutes + requested <= max_minutes)


def lapse_amount(balance, credits, consumed, scope='All Remaining Balance'):
    balance, credits, consumed = map(number, (balance, credits, consumed))
    if scope == 'Current Month Credit':
        return max(Decimal('0'), min(balance, max(credits - consumed, Decimal('0'))))
    if scope != 'All Remaining Balance':
        raise ValueError('Invalid lapse scope.')
    return max(Decimal('0'), balance)
