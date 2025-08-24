from datetime import date, datetime
from decimal import Decimal
from ..extensions import db
from ..models.investments import InvestmentTrade, InvestmentValuation

D = Decimal

def _to_date(d):
    if isinstance(d, date):
        return d
    return datetime.strptime(d, "%Y-%m-%d").date()

def wac_position_asof(investment_id: int, as_of):
    """Compute units on hand, total cost, avg cost, realised G/L to date using WAC."""
    as_of = _to_date(as_of)
    trades = (InvestmentTrade.query
              .filter(InvestmentTrade.investment_id==investment_id,
                      InvestmentTrade.trade_date<=as_of)
              .order_by(InvestmentTrade.trade_date, InvestmentTrade.id)
              .all())

    units = D('0')
    total_cost = D('0')  # book cost of holding
    realised_gl = D('0')

    for t in trades:
        units_t = D(str(t.units))
        if t.type == 'BUY':
            # Increase position
            add_cost = D(str(t.total_consideration_base))
            total_cost = total_cost + add_cost
            units = units + units_t
        elif t.type == 'SELL':
            if units <= 0:
                # No position; treat cost relieved as zero (avoid div by zero)
                relieved = D('0')
            else:
                avg_cost = total_cost / units
                relieved = (units_t * avg_cost).quantize(D('0.01'))
            proceeds = D(str(t.total_consideration_base))
            realised_gl += (proceeds - relieved)
            total_cost = (total_cost - relieved)
            units = units - units_t

    avg_cost = (total_cost / units).quantize(D('0.000001')) if units != 0 else D('0.000000')

    # latest valuation on/before as_of
    val = (InvestmentValuation.query
           .filter(InvestmentValuation.investment_id==investment_id,
                   InvestmentValuation.valuation_date<=as_of)
           .order_by(InvestmentValuation.valuation_date.desc(), InvestmentValuation.id.desc())
           .first())
    mv_per_unit = D(str(val.market_value_per_unit_base)) if val else None
    total_mv = (units * mv_per_unit).quantize(D('0.01')) if (mv_per_unit is not None) else None
    unrealised = (total_mv - total_cost).quantize(D('0.01')) if (total_mv is not None) else None

    return {
        "units": float(units),
        "avg_cost_per_unit": float(avg_cost),
        "total_cost": float(total_cost.quantize(D('0.01'))),
        "mv_per_unit": (float(mv_per_unit) if mv_per_unit is not None else None),
        "total_market": (float(total_mv) if total_mv is not None else None),
        "unrealised_gl": (float(unrealised) if unrealised is not None else None),
        "realised_gl_to_date": float(realised_gl.quantize(D('0.01')))
    }

def timeseries(investment_id: int, date_from, date_to):
    """Monthly points from date_from to date_to: cost (book) and market (from valuations)."""
    from calendar import monthrange
    date_from = _to_date(date_from)
    date_to = _to_date(date_to)
    # Build month-end points
    points = []
    cur = date(date_from.year, date_from.month, 1)
    # Normalize to first of month
    while cur <= date_to:
        last_day = monthrange(cur.year, cur.month)[1]
        as_of = date(cur.year, cur.month, last_day)
        pos = wac_position_asof(investment_id, as_of)
        points.append({
            "date": as_of.isoformat(),
            "cost": pos["total_cost"],
            "market": pos["total_market"]
        })
        # increment month
        if cur.month == 12:
            cur = date(cur.year+1, 1, 1)
        else:
            cur = date(cur.year, cur.month+1, 1)
    return points
