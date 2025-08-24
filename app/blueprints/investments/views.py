from flask import Blueprint, render_template, request, redirect, url_for, flash
from datetime import datetime as dt
from decimal import Decimal
from ...extensions import db
from ...models.investments import InvestmentInstrument, InvestmentTrade
from ...models.accounting import Account
from sqlalchemy import func

bp = Blueprint('investments', __name__)

@bp.route('/')
def index():
    from decimal import Decimal
    from datetime import date as _date
    from sqlalchemy import func, and_
    from ...models.investments import InvestmentInstrument, InvestmentTrade, InvestmentValuation
    from ...models.accounting import Account

    as_of = request.args.get('as_of') or _date.today().isoformat()

    # 1) Fetch all trades joined to instruments and accounts
    trades = (db.session.query(InvestmentTrade, InvestmentInstrument, Account)
              .join(InvestmentInstrument, InvestmentInstrument.id == InvestmentTrade.instrument_id)
              .outerjoin(Account, Account.id == InvestmentTrade.holding_account_id)
              .order_by(Account.code.nulls_last(), InvestmentInstrument.instrument_code, InvestmentTrade.trade_date, InvestmentTrade.id)
              .all())

    # 2) Prefetch latest valuation per instrument_id <= as_of
    sub = (db.session.query(
                InvestmentValuation.instrument_id.label('iid'),
                func.max(InvestmentValuation.valuation_date).label('vdate')
           )
           .filter(InvestmentValuation.valuation_date <= as_of)
           .group_by(InvestmentValuation.instrument_id)
           ).subquery()
    val_rows = (db.session.query(
                    InvestmentValuation.instrument_id,
                    InvestmentValuation.mv_per_unit_base,
                    InvestmentValuation.valuation_date
                )
                .join(sub, and_(sub.c.iid == InvestmentValuation.instrument_id,
                                sub.c.vdate == InvestmentValuation.valuation_date))
                ).all()
    val_map = {iid: (Decimal(str(mv)), vdate) for iid, mv, vdate in val_rows}

    # 3) Build grouped positions per account
    groups = {}
    unassigned = {}
    def add_row(bucket, inst, trade):
        pos = bucket.setdefault(inst.id, {
            'code': inst.instrument_code,
            'name': inst.name,
            'units': Decimal('0'),
            'cost': Decimal('0'),
            'realised': Decimal('0'),
        })
        amt = Decimal(str(trade.total_base or 0))
        if trade.action.upper() == 'BUY':
            pos['units'] += Decimal(str(trade.units))
            pos['cost'] += amt
        else:  # SELL
            if pos['units'] > 0:
                avg = (pos['cost'] / pos['units']) if pos['units'] != 0 else Decimal('0')
                cost_out = avg * Decimal(str(trade.units))
            else:
                cost_out = Decimal('0')
            proceeds = amt  # expected positive
            pos['realised'] += (proceeds - cost_out)
            pos['units'] -= Decimal(str(trade.units))
            pos['cost'] -= cost_out

    for t, inst, acct in trades:
        if acct is None:
            add_row(unassigned, inst, t)
        else:
            bucket = groups.setdefault(acct.id, {'acct': acct, 'insts': {}})
            add_row(bucket['insts'], inst, t)

    # 4) Build template objects, including MV/unrealised & totals
    def build_rows(insts_dict):
        rows = []
        tot_units = tot_cost = tot_mv = tot_unr = Decimal('0')
        for iid, pos in sorted(insts_dict.items(), key=lambda kv: kv[1]['code']):
            units = pos['units']; cost = pos['cost']
            avg = (cost / units) if units != 0 else Decimal('0')
            mv_unit = total_mv = unreal = None
            vm = val_map.get(iid)
            if vm and units != 0:
                mv_unit = vm[0]
                total_mv = (mv_unit * units).quantize(Decimal('0.01'))
                unreal = (total_mv - cost).quantize(Decimal('0.01'))
                tot_mv += total_mv; tot_unr += unreal
            tot_units += units; tot_cost += cost
            rows.append(type('R', (), {
                'instrument_code': pos['code'],
                'name': pos['name'],
                'units': float(units),
                'cost_base': float(cost),
                'avg_cost_per_unit': float(avg),
                'mv_per_unit': float(mv_unit) if mv_unit is not None else None,
                'total_mv': float(total_mv) if total_mv is not None else None,
                'unrealised': float(unreal) if unreal is not None else None,
            }))
        return rows, tot_units, tot_cost, tot_mv, tot_unr

    groups_out = []
    for aid, data in sorted(groups.items(), key=lambda kv: (kv[1]['acct'].code,)):
        rows, tu, tc, tmv, tunr = build_rows(data['insts'])
        groups_out.append(type('A', (), {
            'code': data['acct'].code,
            'name': data['acct'].name,
            'rows': rows,
            'tot_units': float(tu),
            'tot_cost': float(tc),
            'tot_mv': float(tmv),
            'tot_unrealised': float(tunr),
        }))

    unassigned_out = None
    if unassigned:
        rows, tu, tc, tmv, tunr = build_rows(unassigned)
        unassigned_out = type('U', (), {
            'rows': rows,
            'tot_units': float(tu),
            'tot_cost': float(tc),
            'tot_mv': float(tmv),
            'tot_unrealised': float(tunr),
        })

    return render_template('investments_index_grouped_mv.html',
                           groups=groups_out, unassigned=unassigned_out,
                           as_of=as_of)

@bp.route('/import/trades', methods=['GET','POST'])
def import_trades():
    if request.method == 'GET':
        return render_template('investments_import.html', result=None)

    file = request.files.get('file')
    if not file:
        flash('No file uploaded.', 'error')
        return render_template('investments_import.html', result=None)

    try:
        text = file.read().decode('utf-8-sig')
    except Exception:
        flash('Could not read file as UTF-8.', 'error')
        return render_template('investments_import.html', result=None)

    # Normalise fully-quoted lines (if any)
    lines = text.splitlines()
    if lines and lines[0].startswith('"') and lines[0].endswith('"'):
        if all((ln.startswith('"') and ln.endswith('"')) or ln == '' for ln in lines):
            lines = [ln[1:-1] if ln.startswith('"') and ln.endswith('"') else ln for ln in lines]
            text = "\n".join(lines)

    import csv
    from io import StringIO
    reader = csv.DictReader(StringIO(text))
    required = {'instrument_code','date','action','units'}
    missing = [c for c in required if c not in reader.fieldnames]
    if missing:
        flash(f"CSV missing required columns: {', '.join(missing)}", 'error')
        return render_template('investments_import.html', result=None)

    has_holding = 'holding_account_code' in reader.fieldnames

    update_names = bool(request.form.get('update_names'))
    imported = skipped = 0
    inst_created = inst_updated = 0
    errors = []

    # cache instruments by code
    inst_map = {i.instrument_code: i for i in InvestmentInstrument.query.all()}
    acct_map = {a.code: a for a in Account.query.all()}

    for i, row in enumerate(reader, start=2):
        try:
            code = (row.get('instrument_code') or '').strip()
            if not code:
                raise ValueError('instrument_code required')
            name = (row.get('name') or '').strip() or code
            date_s = (row.get('date') or '').strip()
            action = (row.get('action') or '').strip().upper()
            if action not in ('BUY','SELL'):
                raise ValueError('action must be BUY or SELL')
            units = Decimal((row.get('units') or '0').strip())
            if units <= 0:
                raise ValueError('units must be > 0')

            price_f = row.get('price_foreign'); fees_f = row.get('fees_foreign')
            curr = (row.get('currency_code') or 'GBP').strip().upper()
            fx = Decimal((row.get('fx_rate_to_base') or ('1.0' if curr=='GBP' else '0')).strip())
            total_f = row.get('total_foreign')
            total_b = row.get('total_base')
            memo = (row.get('memo') or '').strip()

            # Upsert instrument
            inst = inst_map.get(code)
            if not inst:
                inst = InvestmentInstrument(instrument_code=code, name=name, base_currency='GBP')
                db.session.add(inst); db.session.flush()
                inst_map[code] = inst
                inst_created += 1
            else:
                if update_names and name and inst.name != name:
                    inst.name = name
                    inst_updated += 1

            # compute totals if missing
            price_f_d = Decimal(str(price_f)) if price_f not in (None,'') else None
            fees_f_d = Decimal(str(fees_f)) if fees_f not in (None,'') else Decimal('0')
            if total_f in (None, '') and price_f_d is not None:
                total_f_d = (price_f_d * units + fees_f_d)
            else:
                total_f_d = Decimal(str(total_f)) if total_f not in (None,'') else None

            if total_b in (None, ''):
                if total_f_d is not None and fx and fx != 0:
                    total_b_d = (total_f_d * fx).quantize(Decimal('0.01'))
                else:
                    # last resort: require total_base
                    raise ValueError('total_base missing and cannot compute it (need price_foreign/total_foreign and fx_rate_to_base)')
            else:
                total_b_d = Decimal(str(total_b)).quantize(Decimal('0.01'))

            # Convention: BUY -> total_base positive (cash out), SELL -> total_base positive (cash in)
            # For holdings we will subtract cost using avg cost when SELLs are processed in summary.
            if action == 'SELL' and total_b_d < 0:
                total_b_d = -total_b_d  # normalise to positive proceeds

            holding_acct_id = None
            if has_holding:
                holding_code = (row.get('holding_account_code') or '').strip()
                if holding_code:
                    acct = acct_map.get(holding_code)
                    if not acct:
                        raise ValueError(f"Unknown holding_account_code '{holding_code}'")
                    holding_acct_id = acct.id


            t = InvestmentTrade(
                instrument_id=inst.id,
                trade_date=dt.strptime(date_s, '%Y-%m-%d').date(),
                action=action,
                units=float(units),
                price_foreign=float(price_f_d) if price_f_d is not None else None,
                fees_foreign=float(fees_f_d) if fees_f_d is not None else None,
                currency_code=curr,
                fx_rate_to_base=float(fx) if fx else None,
                total_foreign=float(total_f_d) if total_f_d is not None else None,
                total_base=float(total_b_d),
                memo=memo
            )
            db.session.add(t)
            imported += 1
        except Exception as ex:
            skipped += 1
            errors.append(f"Row {i}: {ex}")

    db.session.commit()
    result = type('X', (), {
        'imported': imported,
        'skipped': skipped,
        'errors': errors,
        'instruments_created': inst_created,
        'instruments_updated': inst_updated,
    })
    return render_template('investments_import.html', result=result)

# --- Manual Trade Entry ---
@bp.route('/trades/new', methods=['GET','POST'])
def new_trade():
    from decimal import Decimal
    from ...models.investments import InvestmentInstrument, InvestmentTrade
    from ...models.accounting import Account
    errors = []

    accounts = Account.query.order_by(Account.code).all()

    if request.method == 'GET':
        return render_template('investments_trade_new_with_account.html', errors=None, accounts=accounts)

    form = request.form
    code = (form.get('instrument_code') or '').strip()
    name = (form.get('name') or '').strip()
    date_s = (form.get('date') or '').strip()
    action = (form.get('action') or '').strip().upper()
    units_s = (form.get('units') or '').strip()
    holding_account_id = form.get('holding_account_id')

    if not code:
        errors.append('Instrument code is required')
    if not date_s:
        errors.append('Date is required')
    if action not in ('BUY','SELL'):
        errors.append('Action must be BUY or SELL')
    try:
        units = Decimal(units_s)
        if units <= 0:
            errors.append('Units must be > 0')
    except Exception:
        errors.append('Units must be a number')

    if not holding_account_id:
        errors.append('Holding account is required')

    if errors:
        return render_template('investments_trade_new_with_account.html', errors=errors, accounts=accounts)

    inst = InvestmentInstrument.query.filter_by(instrument_code=code).first()
    if not inst:
        inst = InvestmentInstrument(instrument_code=code, name=name or code, base_currency='GBP')
        db.session.add(inst); db.session.flush()
    elif name and inst.name != name:
        inst.name = name

    price_f = form.get('price_foreign'); fees_f = form.get('fees_foreign')
    curr = (form.get('currency_code') or 'GBP').strip().upper()
    fx_s = form.get('fx_rate_to_base') or ('1.0' if curr == 'GBP' else '0')
    tot_f = form.get('total_foreign'); tot_b = form.get('total_base')
    memo = (form.get('memo') or '').strip()

    def D(x): return Decimal(str(x))

    price_f_d = (D(price_f) if price_f not in (None, '') else None)
    fees_f_d = (D(fees_f) if fees_f not in (None, '') else D('0'))
    try:
        fx = D(fx_s) if fx_s not in (None, '') else None
    except Exception:
        errors.append('FX rate must be a number, or leave blank/1.0 for GBP'); fx = None

    if tot_f in (None, '') and price_f_d is not None:
        tot_f_d = price_f_d * units + fees_f_d
    else:
        tot_f_d = (D(tot_f) if tot_f not in (None, '') else None)

    if tot_b in (None, ''):
        if tot_f_d is not None and fx and fx != 0:
            tot_b_d = (tot_f_d * fx).quantize(Decimal('0.01'))
        elif curr == 'GBP' and tot_f_d is not None:
            tot_b_d = tot_f_d.quantize(Decimal('0.01'))
        else:
            errors.append('Provide Total (GBP) or Total (foreign) + FX rate')
            return render_template('investments_trade_new_with_account.html', errors=errors, accounts=accounts)
    else:
        try:
            tot_b_d = D(tot_b).quantize(Decimal('0.01'))
        except Exception:
            errors.append('Total (GBP) must be a number')
            return render_template('investments_trade_new_with_account.html', errors=errors, accounts=accounts)

    if action == 'SELL' and tot_b_d < 0:
        tot_b_d = -tot_b_d

    t = InvestmentTrade(
        instrument_id=inst.id,
        holding_account_id=int(holding_account_id),
        trade_date=dt.strptime(date_s, '%Y-%m-%d').date(),
        action=action,
        units=float(units),
        price_foreign=float(price_f_d) if price_f_d is not None else None,
        fees_foreign=float(fees_f_d) if fees_f_d is not None else None,
        currency_code=curr,
        fx_rate_to_base=float(fx) if fx is not None else (1.0 if curr == 'GBP' else None),
        total_foreign=float(tot_f_d) if tot_f_d is not None else None,
        total_base=float(tot_b_d),
        memo=memo
    )
    db.session.add(t); db.session.commit()

    if form.get('action_btn') == 'save_add':
        return redirect(url_for('investments.new_trade'))
    flash('Trade saved.', 'success')
    return redirect(url_for('investments.index'))

@bp.route('/import/valuations', methods=['GET','POST'])
def import_valuations():
    from io import StringIO
    import csv, re
    from datetime import datetime as dt, date as _date
    from decimal import Decimal
    from ...extensions import db
    from ...models.investments import InvestmentInstrument, InvestmentValuation
    from flask import request, render_template, flash

    def parse_val_date(s: str):
        s = (s or "").strip()
        # ISO first
        for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
            try: return dt.strptime(s, fmt).date()
            except ValueError: pass
        # UK day-first
        for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y"):
            try: return dt.strptime(s, fmt).date()
            except ValueError: pass
        m = re.match(r"^\s*(\d{1,2})[\/\-.](\d{1,2})[\/\-.](\d{2,4})\s*$", s)
        if m:
            d, mth, y = map(int, m.groups())
            if y < 100: y += 2000
            return _date(y, mth, d)
        raise ValueError(f"Unrecognised date '{s}' (use YYYY-MM-DD or DD/MM/YYYY).")

    if request.method == 'GET':
        return render_template('investments_import_valuations.html', result=None)

    file = request.files.get('file')
    if not file:
        flash('No file uploaded.', 'error')
        return render_template('investments_import_valuations.html', result=None)

    try:
        text = file.read().decode('utf-8-sig')
    except Exception:
        flash('Could not read file as UTF-8.', 'error')
        return render_template('investments_import_valuations.html', result=None)

    # Handle fully-quoted CSVs
    lines = text.splitlines()
    if lines and lines[0].startswith('"') and lines[0].endswith('"'):
        if all((ln.startswith('"') and ln.endswith('"')) or ln == '' for ln in lines):
            lines = [ln[1:-1] if ln.startswith('"') and ln.endswith('"') else ln for ln in lines]
            text = "\n".join(lines)

    reader = csv.DictReader(StringIO(text))

    # Accept either valuation_date or date as the date column
    fns = reader.fieldnames or []
    required_any = [
        ('instrument_code', 'instrument_code'),
        ('valuation_date or date', 'valuation_date' if 'valuation_date' in fns else ('date' if 'date' in fns else None)),
        ('mv_per_unit_base', 'mv_per_unit_base')
    ]
    missing = [label for label, key in required_any if key is None]
    if missing:
        flash(f"CSV missing required column(s): {', '.join(missing)}", 'error')
        return render_template('investments_import_valuations.html', result=None)

    date_key = 'valuation_date' if 'valuation_date' in fns else 'date'
    update_names = bool(request.form.get('update_names'))

    created = updated = skipped = 0
    errors = []

    # Cache instruments by code
    inst_map = {i.instrument_code: i for i in InvestmentInstrument.query.all()}

    for i, row in enumerate(reader, start=2):
        try:
            code = (row.get('instrument_code') or '').strip()
            if not code:
                raise ValueError('instrument_code required')
            name = (row.get('name') or '').strip() or code

            vdate = parse_val_date(row.get(date_key))
            mv = Decimal(str(row.get('mv_per_unit_base'))).quantize(Decimal('0.000001'))

            inst = inst_map.get(code)
            if not inst:
                inst = InvestmentInstrument(instrument_code=code, name=name, base_currency='GBP')
                db.session.add(inst); db.session.flush()
                inst_map[code] = inst
            elif update_names and name and inst.name != name:
                inst.name = name

            # Upsert by (instrument_id, valuation_date)
            existing = (InvestmentValuation.query
                        .filter_by(instrument_id=inst.id, valuation_date=vdate)
                        .first())
            if existing:
                existing.mv_per_unit_base = float(mv)
                updated += 1
            else:
                db.session.add(InvestmentValuation(
                    instrument_id=inst.id,
                    valuation_date=vdate,
                    mv_per_unit_base=float(mv)
                ))
                created += 1

        except Exception as ex:
            skipped += 1
            errors.append(f"Row {i}: {ex}")

    db.session.commit()
    result = type('X', (), dict(created=created, updated=updated, skipped=skipped, errors=errors))
    return render_template('investments_import_valuations.html', result=result)

# --- Manual Valuation Entry & List ---
@bp.route('/valuations/new', methods=['GET','POST'])
def new_valuation():
    from datetime import date as _date
    from decimal import Decimal
    from ...extensions import db
    from ...models.investments import InvestmentInstrument, InvestmentValuation
    errors = []

    instruments = InvestmentInstrument.query.order_by(InvestmentInstrument.instrument_code).all()

    if request.method == 'GET':
        return render_template('investments_valuation_new.html', instruments=instruments, today=_date.today().isoformat(), errors=None)

    form = request.form
    inst_id = form.get('instrument_id')
    vdate_s = form.get('valuation_date')
    mv_s = form.get('mv_per_unit_base')

    if not inst_id:
        errors.append('Instrument is required.')
    if not vdate_s:
        errors.append('Valuation date is required.')
    if not mv_s:
        errors.append('MV per unit is required.')

    if errors:
        return render_template('investments_valuation_new.html', instruments=instruments, today=_date.today().isoformat(), errors=errors)

    try:
        inst_id = int(inst_id)
        vdate = _date.fromisoformat(vdate_s)
        mv = Decimal(mv_s)
    except Exception:
        errors.append('Invalid date or number.')
        return render_template('investments_valuation_new.html', instruments=instruments, today=_date.today().isoformat(), errors=errors)

    # Upsert by (instrument_id, valuation_date)
    existing = (InvestmentValuation.query
                .filter_by(instrument_id=inst_id, valuation_date=vdate)
                .first())
    if existing:
        existing.mv_per_unit_base = float(mv)
    else:
        db.session.add(InvestmentValuation(
            instrument_id=inst_id,
            valuation_date=vdate,
            mv_per_unit_base=float(mv)
        ))
    db.session.commit()

    if form.get('action_btn') == 'save_add':
        return redirect(url_for('investments.new_valuation'))
    return redirect(url_for('investments.valuations'))

@bp.route('/valuations')
def valuations():
    from sqlalchemy import and_
    from ...models.investments import InvestmentInstrument, InvestmentValuation
    q = (db.session.query(InvestmentValuation, InvestmentInstrument)
         .join(InvestmentInstrument, InvestmentInstrument.id == InvestmentValuation.instrument_id))

    inst_id = request.args.get('instrument_id', type=int)
    dfrom = request.args.get('from')
    dto = request.args.get('to')

    if inst_id:
        q = q.filter(InvestmentValuation.instrument_id == inst_id)
    if dfrom:
        q = q.filter(InvestmentValuation.valuation_date >= dfrom)
    if dto:
        q = q.filter(InvestmentValuation.valuation_date <= dto)

    q = q.order_by(InvestmentInstrument.instrument_code, InvestmentValuation.valuation_date.desc())
    rows = [type('R', (), dict(code=i.instrument_code, name=i.name, date=v.valuation_date, mv=v.mv_per_unit_base))
            for v, i in q.all()]

    instruments = InvestmentInstrument.query.order_by(InvestmentInstrument.instrument_code).all()
    return render_template('investments_valuations_list.html', rows=rows, instruments=instruments)

# --- Trades List + Edit/Delete ---
@bp.route('/trades')
def trades():
    from ...models.investments import InvestmentTrade, InvestmentInstrument
    from ...models.accounting import Account

    # Parse filters
    code = request.args.get('instrument_code', '').strip()
    selected_account_id = request.args.get('account_id', type=int)
    dfrom = request.args.get('from')
    dto = request.args.get('to')

    q = (db.session.query(InvestmentTrade, InvestmentInstrument, Account)
         .join(InvestmentInstrument, InvestmentInstrument.id == InvestmentTrade.instrument_id)
         .outerjoin(Account, Account.id == InvestmentTrade.holding_account_id))

    if code:
        q = q.filter(InvestmentInstrument.instrument_code.ilike(f"%{code}%"))
    if selected_account_id:
        q = q.filter(InvestmentTrade.holding_account_id == selected_account_id)
    if dfrom:
        q = q.filter(InvestmentTrade.trade_date >= dfrom)
    if dto:
        q = q.filter(InvestmentTrade.trade_date <= dto)

    q = q.order_by(InvestmentTrade.trade_date.desc(), InvestmentTrade.id.desc())

    rows = [type('R', (), dict(
        id=t.id,
        date=t.trade_date,
        code=i.instrument_code,
        name=i.name,
        action=t.action,
        units=t.units,
        total_base=t.total_base,
        acct_code=(a.code if a else None),
        acct_name=(a.name if a else None),
        memo=t.memo,
    )) for t,i,a in q.all()]

    # Pass accounts as simple objects
    accounts = [type('A', (), dict(id=a.id, code=a.code, name=a.name))
                for a in Account.query.order_by(Account.code).all()]

    return render_template('investments_trades_list.html',
                           rows=rows, accounts=accounts,
                           selected_account_id=selected_account_id,
                           instr_code_filter=code, dfrom=dfrom, dto=dto)

import re
from datetime import datetime as dt
from decimal import Decimal
def parse_trade_date(s: str):
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return dt.strptime(s, fmt).date()
        except ValueError:
            pass
    m = re.match(r"^(\d{1,2})[\/\-.](\d{1,2})[\/\-.](\d{2,4})$", s)
    if m:
        d, mo, y = map(int, m.groups())
        if y < 100: y += 2000
        return dt(y, mo, d).date()
    raise ValueError(f"Unrecognised date '{s}'. Use YYYY-MM-DD or DD/MM/YYYY.")

@bp.route('/trades/<int:trade_id>/edit', methods=['GET','POST'])
def edit_trade(trade_id):
    from ...models.investments import InvestmentTrade, InvestmentInstrument
    from ...models.accounting import Account

    t = InvestmentTrade.query.get_or_404(trade_id)
    accounts = Account.query.order_by(Account.code).all()
    errors = []

    if request.method == 'POST':
        if request.form.get('action_btn') == 'delete':
            db.session.delete(t); db.session.commit()
            flash('Trade deleted.', 'success')
            return redirect(url_for('investments.trades'))

        # Instrument upsert
        code = (request.form.get('instrument_code') or '').strip()
        name = (request.form.get('name') or '').strip()
        if not code:
            errors.append('Instrument code is required.')
        inst = InvestmentInstrument.query.filter_by(instrument_code=code).first()
        if not inst:
            inst = InvestmentInstrument(instrument_code=code, name=name or code, base_currency='GBP')
            db.session.add(inst); db.session.flush()
        elif name and inst.name != name:
            inst.name = name

        # Assign fields
        try:
            t.instrument_id = inst.id
            t.trade_date = parse_trade_date(request.form.get('date'))
            action = (request.form.get('action') or '').strip().upper()
            if action not in ('BUY','SELL'): raise ValueError('Action must be BUY or SELL')
            t.action = action
            t.units = float(Decimal(request.form.get('units') or '0'))
            # Amounts
            def opt_dec(key):
                v = request.form.get(key)
                if v in (None, ''): return None
                return float(Decimal(v))
            t.price_foreign = opt_dec('price_foreign')
            t.fees_foreign = opt_dec('fees_foreign')
            t.currency_code = (request.form.get('currency_code') or '').strip().upper() or None
            fx = request.form.get('fx_rate_to_base')
            t.fx_rate_to_base = float(Decimal(fx)) if fx not in (None,'') else None
            t.total_foreign = opt_dec('total_foreign')
            tb = request.form.get('total_base')
            t.total_base = float(Decimal(tb)) if tb not in (None,'') else None
            # Holding account
            ha = request.form.get('holding_account_id')
            t.holding_account_id = int(ha) if ha not in (None,'') else None
            # Memo
            t.memo = (request.form.get('memo') or '').strip()
        except Exception as ex:
            errors.append(str(ex))

        if not errors:
            # Normalise SELL proceeds to positive
            if t.action == 'SELL' and t.total_base is not None and t.total_base < 0:
                t.total_base = -t.total_base
            db.session.commit()
            flash('Trade updated.', 'success')
            return redirect(url_for('investments.trades'))

    # GET or errors: render form with current values
    inst = InvestmentInstrument.query.get(t.instrument_id)
    ctx = dict(
        inst_code=inst.instrument_code if inst else '',
        inst_name=inst.name if inst else '',
        holding_account_id=t.holding_account_id,
        trade_date=t.trade_date.isoformat() if t.trade_date else '',
        action=t.action,
        units=t.units,
        price_foreign=t.price_foreign if t.price_foreign is not None else '',
        fees_foreign=t.fees_foreign if t.fees_foreign is not None else '',
        currency_code=t.currency_code or '',
        fx_rate_to_base=t.fx_rate_to_base if t.fx_rate_to_base is not None else '',
        total_foreign=t.total_foreign if t.total_foreign is not None else '',
        total_base=t.total_base if t.total_base is not None else '',
        memo=t.memo or '',
        accounts=accounts,
        errors=errors or None,
    )
    return render_template('investments_trade_edit.html', **ctx)
