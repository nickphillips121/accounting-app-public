from flask import Blueprint, render_template, request, redirect, url_for, flash
from datetime import datetime
from decimal import Decimal
from ...extensions import db
from ...models.fixed_assets import FixedAsset, DepreciationRun
from ...models.accounting import Account
from ...services.depreciation import build_depreciation_schedule, post_run, unpost_run, post_due_to_date
from sqlalchemy import func

bp = Blueprint('fixed_assets', __name__)

@bp.route('/assets', methods=['GET','POST'])
def assets():
    accounts = Account.query.order_by(Account.code).all()
    if request.method == 'POST':
        code = request.form.get('asset_code','').strip()
        name = request.form.get('name','').strip()
        purchase_date = request.form.get('purchase_date')
        cost_base = request.form.get('cost_base')
        life_months = request.form.get('useful_life_months')
        salvage = request.form.get('salvage_value_base') or '0'
        asset_account_id = int(request.form.get('asset_account_id'))
        accum_dep_account_id = int(request.form.get('accum_dep_account_id'))
        dep_expense_account_id = int(request.form.get('dep_expense_account_id'))
        if not code or not name:
            flash('Asset code and name are required.', 'error'); return redirect(url_for('fixed_assets.assets'))
        try:
            pd = datetime.strptime(purchase_date, '%Y-%m-%d').date()
            cost = Decimal(cost_base); life = int(life_months); salvage_d = Decimal(salvage)
        except Exception:
            flash('Invalid dates or amounts.', 'error'); return redirect(url_for('fixed_assets.assets'))
        fa = FixedAsset(asset_code=code, name=name, purchase_date=pd, cost_base=float(cost),
                        useful_life_months=life, salvage_value_base=float(salvage_d),
                        asset_account_id=asset_account_id, accum_dep_account_id=accum_dep_account_id,
                        dep_expense_account_id=dep_expense_account_id)
        db.session.add(fa); db.session.commit()
        build_depreciation_schedule(fa)
        flash('Asset created.', 'success')
        return redirect(url_for('fixed_assets.asset_detail', asset_id=fa.id))

    rows = []
    for a in FixedAsset.query.order_by(FixedAsset.created_at.desc()).all():
        posted_sum = db.session.query(func.coalesce(func.sum(DepreciationRun.amount_base),0)).                        filter_by(asset_id=a.id).filter(DepreciationRun.posted_transaction_id!=None).scalar() or 0
        nbv = (a.cost_base - posted_sum)
        rows.append((a, posted_sum, nbv))
    return render_template('registers_assets.html', accounts=accounts, rows=rows)

@bp.route('/assets/<int:asset_id>')
def asset_detail(asset_id):
    a = FixedAsset.query.get_or_404(asset_id)
    build_depreciation_schedule(a)
    runs = DepreciationRun.query.filter_by(asset_id=a.id).order_by(DepreciationRun.period_end).all()
    return render_template('registers_asset_detail.html', a=a, runs=runs)

@bp.route('/assets/<int:asset_id>/post_due', methods=['POST'])
def asset_post_due(asset_id):
    as_of = request.form.get('as_of')
    try:
        from datetime import datetime as dt
        as_of_d = dt.strptime(as_of, '%Y-%m-%d').date()
    except Exception:
        flash('Invalid as-of date.', 'error')
        return redirect(url_for('fixed_assets.asset_detail', asset_id=asset_id))
    posted = post_due_to_date(asset_id, as_of_d)
    flash(f'Posted {len(posted)} periods.', 'success')
    return redirect(url_for('fixed_assets.asset_detail', asset_id=asset_id))

@bp.route('/assets/run/<int:run_id>/post', methods=['POST'])
def asset_run_post(run_id):
    txn = post_run(run_id)
    flash(f'Posted depreciation as Txn {txn}.', 'success')
    r = DepreciationRun.query.get(run_id)
    return redirect(url_for('fixed_assets.asset_detail', asset_id=r.asset_id))

@bp.route('/assets/run/<int:run_id>/unpost', methods=['POST'])
def asset_run_unpost(run_id):
    ok = unpost_run(run_id)
    flash('Unposted depreciation run.' if ok else 'Run was not posted.', 'success' if ok else 'error')
    r = DepreciationRun.query.get(run_id)
    return redirect(url_for('fixed_assets.asset_detail', asset_id=r.asset_id))

@bp.route('/assets/import', methods=['GET','POST'])
def assets_import():
    from flask import request, render_template
    import csv
    from io import StringIO
    from decimal import Decimal
    from datetime import datetime as dt
    from ...models.accounting import Account
    from ...services.depreciation import build_depreciation_schedule

    if request.method == 'GET':
        return render_template('fixed_assets_import.html', result=None)

    file = request.files.get('file')
    if not file:
        flash('No file uploaded.', 'error')
        return render_template('fixed_assets_import.html', result=None)

    try:
        text = file.read().decode('utf-8-sig')
    except Exception:
        flash('Could not read file as UTF-8.', 'error')
        return render_template('fixed_assets_import.html', result=None)

    # Normalise fully-quoted lines (if any)
    lines = text.splitlines()
    if lines and lines[0].startswith('"') and lines[0].endswith('"'):
        if all((ln.startswith('"') and ln.endswith('"')) or ln == '' for ln in lines):
            lines = [ln[1:-1] if ln.startswith('"') and ln.endswith('"') else ln for ln in lines]
            text = "\n".join(lines)

    reader = csv.DictReader(StringIO(text))
    required = {'asset_code','name','purchase_date','cost_base','useful_life_months',
                'salvage_value_base','asset_account_code','accum_dep_account_code','dep_expense_account_code'}
    missing = [c for c in required if c not in reader.fieldnames]
    if missing:
        flash(f"CSV missing required columns: {', '.join(missing)}", 'error')
        return render_template('fixed_assets_import.html', result=None)

    update_existing = bool(request.form.get('update_existing'))
    created = updated = skipped = 0
    errors = []

    # Preload account map by code
    acct_by_code = {a.code: a for a in Account.query.all()}

    for i, row in enumerate(reader, start=2):  # 2 = first data row (after header)
        try:
            code = (row.get('asset_code') or '').strip()
            name = (row.get('name') or '').strip()
            if not code or not name:
                raise ValueError('asset_code and name are required')

            purchase_date = dt.strptime((row.get('purchase_date') or '').strip(), '%Y-%m-%d').date()
            cost = Decimal((row.get('cost_base') or '0').strip())
            life = int((row.get('useful_life_months') or '0').strip())
            salvage = Decimal((row.get('salvage_value_base') or '0').strip())

            a_code = (row.get('asset_account_code') or '').strip()
            ad_code = (row.get('accum_dep_account_code') or '').strip()
            e_code = (row.get('dep_expense_account_code') or '').strip()

            a_acct = acct_by_code.get(a_code)
            ad_acct = acct_by_code.get(ad_code)
            e_acct = acct_by_code.get(e_code)
            if not (a_acct and ad_acct and e_acct):
                missing_accts = [x for x,y in [('asset_account_code',a_acct),('accum_dep_account_code',ad_acct),('dep_expense_account_code',e_acct)] if y is None]
                raise ValueError(f"Unknown account code(s): {', '.join(missing_accts)}")

            fa = FixedAsset.query.filter_by(asset_code=code).first()
            if fa:
                if not update_existing:
                    skipped += 1
                    continue
                # update
                fa.name = name
                fa.purchase_date = purchase_date
                fa.cost_base = float(cost)
                fa.useful_life_months = life
                fa.salvage_value_base = float(salvage)
                fa.asset_account_id = a_acct.id
                fa.accum_dep_account_id = ad_acct.id
                fa.dep_expense_account_id = e_acct.id
                db.session.add(fa)
                updated += 1
            else:
                fa = FixedAsset(
                    asset_code=code, name=name, purchase_date=purchase_date,
                    cost_base=float(cost), useful_life_months=life, salvage_value_base=float(salvage),
                    asset_account_id=a_acct.id, accum_dep_account_id=ad_acct.id, dep_expense_account_id=e_acct.id
                )
                db.session.add(fa)
                created += 1

            db.session.flush()
            build_depreciation_schedule(fa)

        except Exception as ex:
            skipped += 1
            errors.append(f"Row {i}: {ex}")

    db.session.commit()
    result = type('X', (), {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors})
    return render_template('fixed_assets_import.html', result=result)