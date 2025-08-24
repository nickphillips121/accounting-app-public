from flask import Blueprint, render_template, request, current_app
from sqlalchemy import func
from datetime import date, timedelta
from ...extensions import db
from ...models.reporting import ReportCategory

bp = Blueprint('reports', __name__)

# ------------- Introspection helpers (no hard-coded class names) -------------

def _iter_mapped_classes():
    try:
        # SQLAlchemy 2.x
        for m in db.Model.registry.mappers:  # type: ignore[attr-defined]
            yield m.class_
    except Exception:
        return []

def _cols_of(cls):
    try:
        return {c.name for c in cls.__table__.columns}  # type: ignore[attr-defined]
    except Exception:
        return set()

def _pick_account_model():
    Account = None
    for cls in _iter_mapped_classes():
        cols = _cols_of(cls)
        tname = getattr(getattr(cls, "__table__", None), "name", "").lower()
        if {"id","code","name"}.issubset(cols) and (tname == "accounts" or "account" in cls.__name__.lower()):
            Account = cls
            break
    if Account is None:
        # fallback: any class with id+code+name
        for cls in _iter_mapped_classes():
            cols = _cols_of(cls)
            if {"id","code","name"}.issubset(cols):
                Account = cls; break
    if Account is None:
        raise ImportError("Could not locate Account model via mappers.")
    return Account

_AMOUNT_CANDIDATES = ("base_amount","amount_base","amount","base_amount_gbp","gbp_amount","home_amount")
_LINE_DATE_CANDS   = ("date","txn_date","transaction_date","posting_date","gl_date")
_ENTRY_DATE_CANDS  = ("date","doc_date","posting_date","entry_date")

def _pick_journal_line_and_entry_models():
    JL = JE = None
    for cls in _iter_mapped_classes():
        cols = _cols_of(cls)
        if "account_id" in cols and any(a in cols for a in _AMOUNT_CANDIDATES):
            JL = cls
            break
    if JL is None:
        raise ImportError("Could not locate a journal line model via mappers (need account_id + amount column).")

    # Entry is optional; only needed if we must read date from it
    if "entry_id" in _cols_of(JL):
        # find any mapped class with id column that *could* be the entry
        for cls in _iter_mapped_classes():
            cols = _cols_of(cls)
            tname = getattr(getattr(cls, "__table__", None), "name", "").lower()
            if "id" in cols and ("entry" in cls.__name__.lower() or "entry" in tname or "journal" in tname):
                JE = cls
                break

    return JL, JE

def _resolve_amount_col(JL):
    for nm in _AMOUNT_CANDIDATES:
        col = getattr(JL, nm, None)
        if col is not None:
            return col
    raise RuntimeError(f"Couldn't resolve amount column on {JL} (tried {_AMOUNT_CANDIDATES}).")

def _resolve_date_cols(JL, JE):
    """Pick a posting date on the line (preferred) or entry (fallback).
    Configurable via app.config:
      - REPORTS_LINE_DATE_COLUMN  = 'your_line_date_col'
      - REPORTS_ENTRY_DATE_COLUMN = 'your_entry_date_col'
    If none found, tries a wide set of common names; finally falls back to
    the first Date/DateTime column or even 'created_at'/'updated_at' to avoid crashing.
    """
    # 1) Explicit config overrides
    override_line = current_app.config.get('REPORTS_LINE_DATE_COLUMN')
    override_entry = current_app.config.get('REPORTS_ENTRY_DATE_COLUMN')

    if override_line:
        col = getattr(JL, override_line, None)
        if col is not None:
            return col, None
        current_app.logger.warning("REPORTS_LINE_DATE_COLUMN='%s' not found on %s", override_line, JL)

    # 2) Try common names on line
    line_names = (
        'date','txn_date','transaction_date','posting_date','gl_date','doc_date',
        'document_date','effective_date','value_date','journal_date','entry_date',
        'period_date','period_end','period_start','line_date','accounting_date',
        'as_of','valuation_date','created_at','updated_at'
    )
    for nm in line_names:
        col = getattr(JL, nm, None)
        if col is not None:
            return col, None

    # 3) If line has a real Date/DateTime typed column, use first
    try:
        for c in JL.__table__.columns:
            if isinstance(c.type, (Date, DateTime)):
                return getattr(JL, c.name), None
    except Exception:
        pass

    # 4) Entry-side resolution
    if JE is not None:
        if override_entry:
            col = getattr(JE, override_entry, None)
            if col is not None:
                return None, col
            current_app.logger.warning("REPORTS_ENTRY_DATE_COLUMN='%s' not found on %s", override_entry, JE)

        entry_names = (
            'date','doc_date','document_date','posting_date','entry_date','journal_date',
            'effective_date','value_date','period_end','period_start','created_at','updated_at'
        )
        for nm in entry_names:
            col = getattr(JE, nm, None)
            if col is not None:
                return None, col

        try:
            for c in JE.__table__.columns:
                if isinstance(c.type, (Date, DateTime)):
                    return None, getattr(JE, c.name)
        except Exception:
            pass

    raise RuntimeError("Couldn't resolve a date column on journal line or entry model. Set REPORTS_LINE_DATE_COLUMN or REPORTS_ENTRY_DATE_COLUMN in app.config.")
def _cfg(key, default):
    return current_app.config.get(key, default)

def _safe_shift_year(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        # Handle Feb 29 on non-leap
        if d.month == 2 and d.day == 29:
            return d.replace(month=2, day=28, year=d.year + years)
        # Fallback: step back until valid then shift
        nd = d
        while True:
            nd = nd - timedelta(days=1)
            try:
                return nd.replace(year=nd.year + years)
            except ValueError:
                continue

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
    # join entry only if date is on entry
    if entry_date_col is not None and hasattr(JL, 'entry_id') and JE is not None:
        q = q.outerjoin(JE, JE.id == JL.entry_id)
    q = q.filter(ReportCategory.statement == statement)
    date_col = line_date_col or entry_date_col
    if as_of is not None:
        q = q.filter(date_col <= as_of)
    else:
        if from_date: q = q.filter(date_col >= from_date)
        if to_date:   q = q.filter(date_col <= to_date)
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

# -------------------------------- ROUTES --------------------------------

@bp.route('/pl')
def pl():
    Account = _pick_account_model()
    JL, JE = _pick_journal_line_and_entry_models()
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
                           total_cur=total_cur, total_cmp=total_cmp,
                           total=total_cur)  # compat

@bp.route('/bs')
def bs():
    Account = _pick_account_model()
    JL, JE = _pick_journal_line_and_entry_models()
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
                           total_cur=total_cur, total_cmp=total_cmp,
                           total=total_cur)  # compat

@bp.route('/tb')
def tb_page():
    """Trial Balance as-of or between dates.
    ?as_of=YYYY-MM-DD (classic) OR ?from=YYYY-MM-DD&to=YYYY-MM-DD
    Add &nonzero=1 to hide zero rows
    """
    Account = _pick_account_model()
    JL, JE = _pick_journal_line_and_entry_models()
    amount_col = _resolve_amount_col(JL)
    line_date_col, entry_date_col = _resolve_date_cols(JL, JE)
    date_col = line_date_col or entry_date_col

    as_of = request.args.get('as_of')
    dfrom = request.args.get('from')
    dto   = request.args.get('to')
    nonzero_only = request.args.get('nonzero') in ('1','true','yes','on')

    q = (db.session.query(
            Account.id, Account.code, Account.name,
            func.coalesce(func.sum(amount_col), 0.0).label('bal'))
         .outerjoin(JL, JL.account_id == Account.id)
    )
    if entry_date_col is not None and hasattr(JL, 'entry_id') and JE is not None:
        q = q.outerjoin(JE, JE.id == JL.entry_id)

    if as_of:
        q = q.filter(date_col <= as_of)
    else:
        if dfrom:
            q = q.filter(date_col >= dfrom)
        if dto:
            q = q.filter(date_col <= dto)

    q = q.group_by(Account.id, Account.code, Account.name).order_by(Account.code)
    rows_db = q.all()

    rows = []
    tot_debit = tot_credit = 0.0
    for _id, code, name, bal in rows_db:
        bal = float(bal or 0.0)
        if nonzero_only and abs(bal) < 0.005:
            continue
        if bal >= 0:
            debit, credit = bal, 0.0
        else:
            debit, credit = 0.0, -bal
        tot_debit += debit; tot_credit += credit
        rows.append(dict(code=code, name=name, debit=debit, credit=credit, balance=bal))

    return render_template('reports_tb.html',
                           rows=rows,
                           as_of=as_of, dfrom=dfrom, dto=dto, nonzero=nonzero_only,
                           tot_debit=tot_debit, tot_credit=tot_credit,
                           diff=(tot_debit - tot_credit))
