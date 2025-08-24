from flask import Blueprint, render_template, request, current_app
from sqlalchemy import func
from datetime import date, timedelta
from importlib import import_module

from ...extensions import db
from ...models.reporting import ReportCategory

bp = Blueprint('financials', __name__)

# ---- Dynamic model resolution ----

def _resolve_models():
    Account = JL = JE = None
    candidates = [
        'app.models.accounting',
        'app.models.journal',
        'app.models.journals',
        'app.models.gl',
        'app.models.general_ledger',
    ]
    line_names = ('JournalLine','GLLine','JournalItem','EntryLine','LedgerLine','PostingLine')
    entry_names = ('JournalEntry','JournalHeader','Entry','LedgerEntry','Posting')
    for modname in candidates:
        try:
            mod = import_module(modname)
        except Exception:
            continue
        Account = Account or getattr(mod, 'Account', None)
        if JL is None:
            for nm in line_names:
                JL = getattr(mod, nm, None)
                if JL is not None:
                    break
        if JE is None:
            for nm in entry_names:
                JE = getattr(mod, nm, None)
                if JE is not None:
                    break
    if Account is None:
        raise ImportError('Could not find Account model in known modules.')
    if JL is None:
        raise ImportError('Could not find a journal line model (tried: %s) in %s' % (line_names, candidates))
    return Account, JL, JE

# ---- Helpers ----

def _cfg(key, default):
    return current_app.config.get(key, default)

def _safe_shift_year(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        if d.month == 2 and d.day == 29:
            return d.replace(month=2, day=28, year=d.year + years)
        nd = d
        while True:
            nd = nd - timedelta(days=1)
            try:
                return nd.replace(year=nd.year + years)
            except ValueError:
                continue

def _resolve_amount_col(JL):
    for name in ('base_amount','amount_base','amount','base_amount_gbp','gbp_amount','home_amount'):
        col = getattr(JL, name, None)
        if col is not None:
            return col
    raise RuntimeError("Couldn't resolve JournalLine amount column; expected one of base_amount/amount_base/amount/... on %s" % JL)

def _resolve_date_cols(JL, JE):
    line_date = None
    for nm in ('date','txn_date','transaction_date','posting_date','gl_date'):
        line_date = getattr(JL, nm, None)
        if line_date is not None:
            break
    if line_date is not None:
        return line_date, None
    if JE is not None:
        entry_date = None
        for nm in ('date','doc_date','posting_date','entry_date'):
            entry_date = getattr(JE, nm, None)
            if entry_date is not None:
                return None, entry_date
    raise RuntimeError("Couldn't resolve a date column on line or entry models.")

def _default_bs_dates(today: date):
    ye_month = _cfg('REPORTING_YEAR_END_MONTH', 8)
    ye_day   = _cfg('REPORTING_YEAR_END_DAY', 31)
    ye_this  = date(today.year, ye_month, ye_day)
    as_of = ye_this if today >= ye_this else date(today.year - 1, ye_month, ye_day)
    as_of_cmp = _safe_shift_year(as_of, -_cfg('COMPARATIVE_OFFSET_YEARS', 1))
    return as_of, as_of_cmp

def _default_pl_ranges(today: date):
    ys_month = _cfg('PL_YEAR_START_MONTH', 9)
    ys_day   = _cfg('PL_YEAR_START_DAY', 1)
    fy_start_this = date(today.year, ys_month, ys_day)
    if today < fy_start_this:
        fy_start_this = date(today.year - 1, ys_month, ys_day)
    cur_from = fy_start_this
    cur_to   = today
    comp_from = _safe_shift_year(cur_from, -_cfg('COMPARATIVE_OFFSET_YEARS', 1))
    comp_to   = _safe_shift_year(cur_to,   -_cfg('COMPARATIVE_OFFSET_YEARS', 1))
    return cur_from, cur_to, comp_from, comp_to

def _sum_by_category(statement: str, Account, JL, JE, amount_col, line_date_col, entry_date_col,
                     from_date=None, to_date=None, as_of=None):
    q = (db.session.query(ReportCategory.id, ReportCategory.code, ReportCategory.name, func.coalesce(func.sum(amount_col), 0.0))
         .join(Account, Account.report_category_id == ReportCategory.id)
         .join(JL, JL.account_id == Account.id))
    # Join to entry only if we need entry date
    if entry_date_col is not None and hasattr(JL, 'entry_id') and JE is not None:
        q = q.outerjoin(JE, JE.id == JL.entry_id)

    q = q.filter(ReportCategory.statement == statement)

    date_col = line_date_col or entry_date_col
    if as_of is not None:
        q = q.filter(date_col <= as_of)
    else:
        if from_date:
            q = q.filter(date_col >= from_date)
        if to_date:
            q = q.filter(date_col <= to_date)

    q = q.group_by(ReportCategory.id, ReportCategory.code, ReportCategory.name)
    return {rid: (code, name, float(total)) for rid, code, name, total in q.all()}

def _merge_current_comparative(cur_map, cmp_map):
    ids = set(cur_map.keys()) | set(cmp_map.keys())
    rows = []
    total_cur = total_cmp = 0.0
    for rid in sorted(ids, key=lambda i: (cur_map.get(i, cmp_map.get(i))[0])):
        code, name = (cur_map.get(rid) or cmp_map.get(rid))[:2]
        cur_amt = cur_map.get(rid, (code, name, 0.0))[2]
        cmp_amt = cmp_map.get(rid, (code, name, 0.0))[2]
        rows.append(dict(code=code, name=name, cur=cur_amt, cmp=cmp_amt))
        total_cur += cur_amt; total_cmp += cmp_amt
    return rows, total_cur, total_cmp

# ---- Routes ----

@bp.route('/reports/pl')
def pl():
    Account, JL, JE = _resolve_models()
    amount_col = _resolve_amount_col(JL)
    line_date_col, entry_date_col = _resolve_date_cols(JL, JE)

    cur_from = request.args.get('from')
    cur_to   = request.args.get('to')
    cmp_from = request.args.get('cf_from')
    cmp_to   = request.args.get('cf_to')
    today = date.today()

    if not (cur_from and cur_to and cmp_from and cmp_to):
        df, dt, cf, ct = _default_pl_ranges(today)
        cur_from = cur_from or df.isoformat()
        cur_to   = cur_to   or dt.isoformat()
        cmp_from = cmp_from or cf.isoformat()
        cmp_to   = cmp_to   or ct.isoformat()

    cur_map = _sum_by_category('PL', Account, JL, JE, amount_col, line_date_col, entry_date_col,
                               from_date=cur_from, to_date=cur_to)
    cmp_map = _sum_by_category('PL', Account, JL, JE, amount_col, line_date_col, entry_date_col,
                               from_date=cmp_from, to_date=cmp_to)
    rows, total_cur, total_cmp = _merge_current_comparative(cur_map, cmp_map)

    return render_template('reports_pl.html',
                           rows=rows,
                           cur_from=cur_from, cur_to=cur_to,
                           cmp_from=cmp_from, cmp_to=cmp_to,
                           total_cur=total_cur, total_cmp=total_cmp, total=total_cur,)

@bp.route('/reports/bs')
def bs():
    Account, JL, JE = _resolve_models()
    amount_col = _resolve_amount_col(JL)
    line_date_col, entry_date_col = _resolve_date_cols(JL, JE)

    as_of     = request.args.get('as_of')
    as_of_cmp = request.args.get('as_of_cmp')
    today = date.today()

    if not (as_of and as_of_cmp):
        d_as_of, d_cmp = _default_bs_dates(today)
        as_of     = as_of     or d_as_of.isoformat()
        as_of_cmp = as_of_cmp or d_cmp.isoformat()

    cur_map = _sum_by_category('BS', Account, JL, JE, amount_col, line_date_col, entry_date_col, as_of=as_of)
    cmp_map = _sum_by_category('BS', Account, JL, JE, amount_col, line_date_col, entry_date_col, as_of=as_of_cmp)
    rows, total_cur, total_cmp = _merge_current_comparative(cur_map, cmp_map)

    return render_template('reports_bs.html',
                           rows=rows,
                           as_of=as_of, as_of_cmp=as_of_cmp,
                           total_cur=total_cur, total_cmp=total_cmp, total=total_cur,)
