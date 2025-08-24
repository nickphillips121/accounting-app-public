from flask import Blueprint, render_template, request, redirect, url_for, flash
from datetime import datetime, date
from decimal import Decimal
from ...extensions import db
from ...models.schedules import Schedule, ScheduleLine
from ...models.accounting import Account
from ...services.schedules import build_schedule_lines, post_line, unpost_line, post_due_to_date

bp = Blueprint('registers', __name__)

@bp.route('/schedules', methods=['GET','POST'])
def schedules():
    # Create new schedule
    accounts = Account.query.order_by(Account.code).all()
    if request.method == 'POST':
        name = request.form.get('name','').strip()
        typ = request.form.get('type')
        start = request.form.get('start_date')
        end = request.form.get('end_date')
        total = request.form.get('total_amount_base')
        debit_id = int(request.form.get('debit_account_id'))
        credit_id = int(request.form.get('credit_account_id'))
        auto_post = bool(request.form.get('auto_post'))

        try:
            start_d = datetime.strptime(start, '%Y-%m-%d').date()
            end_d = datetime.strptime(end, '%Y-%m-%d').date()
            total_amt = Decimal(total)
        except Exception:
            flash('Invalid inputs. Check dates and amount.', 'error')
            return redirect(url_for('registers.schedules'))
        if not name or typ not in ('PREPAYMENT','ACCRUAL'):
            flash('Provide name and valid type.', 'error')
            return redirect(url_for('registers.schedules'))
        if end_d < start_d:
            flash('End date must be on/after start date.', 'error')
            return redirect(url_for('registers.schedules'))

        s = Schedule(
            name=name, type=typ, start_date=start_d, end_date=end_d,
            total_amount_base=float(total_amt), frequency='MONTHLY',
            debit_account_id=debit_id, credit_account_id=credit_id, auto_post=auto_post
        )
        db.session.add(s); db.session.commit()
        build_schedule_lines(s)
        flash('Schedule created.', 'success')
        return redirect(url_for('registers.schedule_detail', schedule_id=s.id))

    # GET: list schedules, show progress
    scheds = Schedule.query.order_by(Schedule.created_at.desc()).all()
    # stats
    rows = []
    for s in scheds:
        total_lines = ScheduleLine.query.filter_by(schedule_id=s.id).count()
        posted = ScheduleLine.query.filter_by(schedule_id=s.id).filter(ScheduleLine.posted_transaction_id!=None).count()
        rows.append((s, total_lines, posted))
    return render_template('registers_schedules.html', accounts=accounts, rows=rows)

@bp.route('/schedules/<int:schedule_id>')
def schedule_detail(schedule_id):
    s = Schedule.query.get_or_404(schedule_id)
    build_schedule_lines(s)  # ensure lines exist/refreshed
    lines = (ScheduleLine.query
             .filter_by(schedule_id=s.id)
             .order_by(ScheduleLine.date)
             .all())
    return render_template('registers_schedule_detail.html', s=s, lines=lines)

@bp.route('/schedules/<int:schedule_id>/post_due', methods=['POST'])
def schedule_post_due(schedule_id):
    as_of = request.form.get('as_of')
    try:
        as_of_d = datetime.strptime(as_of, '%Y-%m-%d').date()
    except Exception:
        flash('Invalid as-of date.', 'error')
        return redirect(url_for('registers.schedule_detail', schedule_id=schedule_id))
    posted = post_due_to_date(schedule_id, as_of_d)
    flash(f'Posted {len(posted)} lines up to {as_of_d}.', 'success')
    return redirect(url_for('registers.schedule_detail', schedule_id=schedule_id))

@bp.route('/schedules/line/<int:line_id>/post', methods=['POST'])
def schedule_line_post(line_id):
    txn_id = post_line(line_id)
    flash(f'Line posted as Txn {txn_id}.', 'success')
    # redirect back to schedule detail
    ln = ScheduleLine.query.get(line_id)
    return redirect(url_for('registers.schedule_detail', schedule_id=ln.schedule_id))

@bp.route('/schedules/line/<int:line_id>/unpost', methods=['POST'])
def schedule_line_unpost(line_id):
    ok = unpost_line(line_id)
    if ok:
        flash('Line unposted.', 'success')
    else:
        flash('Line was not posted.', 'error')
    ln = ScheduleLine.query.get(line_id)
    return redirect(url_for('registers.schedule_detail', schedule_id=ln.schedule_id))


# ---- Fixed Assets ----
from ...models.fixed_assets import FixedAsset, DepreciationRun, monthly_periods, first_day
from ...services.depreciation import build_depreciation_schedule as dep_build, post_run as dep_post, unpost_run as dep_unpost, post_due_to_date as dep_post_due

@bp.route('/assets', methods=['GET','POST'])
def assets():
    # Create new asset
    accounts = Account.query.order_by(Account.code).all()
    if request.method == 'POST':
        name = request.form.get('name','').strip()
        code = request.form.get('asset_code','').strip()
        purchase_date = request.form.get('purchase_date')
        cost_base = request.form.get('cost_base')
        life_months = request.form.get('useful_life_months')
        salvage = request.form.get('salvage_value_base') or '0'
        asset_account_id = int(request.form.get('asset_account_id'))
        accum_dep_account_id = int(request.form.get('accum_dep_account_id'))
        dep_expense_account_id = int(request.form.get('dep_expense_account_id'))
        status = request.form.get("status", "ACTIVE")
        if not name or not code:
            flash('Name and Asset Code are required.', 'error')
            return redirect(url_for('registers.assets'))
        try:
            pd = datetime.strptime(purchase_date, '%Y-%m-%d').date()
            cost = Decimal(cost_base)
            life = int(life_months)
            salvage_d = Decimal(salvage)
        except Exception:
            flash('Invalid dates or amounts.', 'error')
            return redirect(url_for('registers.assets'))
        fa = FixedAsset(
            asset_code=code, name=name, purchase_date=pd, cost_base=float(cost),
            useful_life_months=life, salvage_value_base=float(salvage_d),
            asset_account_id=asset_account_id, accum_dep_account_id=accum_dep_account_id,
            dep_expense_account_id=dep_expense_account_id, status=status
        )
        db.session.add(fa)
        db.session.flush()      # fa.id is now available, no commit yet
        dep_build(fa)           # creates DepreciationRun rows with both dates
        db.session.commit()     # single atomic commit
        
        flash('Asset created.', 'success')
        return redirect(url_for('registers.asset_detail', asset_id=fa.id))

    # GET: list assets with simple NBV calc = cost - posted depreciation to date
    assets = FixedAsset.query.order_by(FixedAsset.created_at.desc()).all()
    rows = []
    from sqlalchemy import func
    for a in assets:
        posted_sum = db.session.query(func.coalesce(func.sum(DepreciationRun.amount_base),0)).filter_by(asset_id=a.id).filter(DepreciationRun.posted_transaction_id!=None).scalar() or 0
        nbv = (a.cost_base - posted_sum) if a.cost_base is not None else 0
        rows.append((a, posted_sum, nbv))
    return render_template('registers_assets.html', accounts=accounts, rows=rows)

@bp.route('/assets/<int:asset_id>')
def asset_detail(asset_id):
    a = FixedAsset.query.get_or_404(asset_id)
    dep_build(a)  # ensure schedule exists
    runs = (DepreciationRun.query
            .filter_by(asset_id=a.id)
            .order_by(DepreciationRun.period_end)
            .all())
    return render_template('registers_asset_detail.html', a=a, runs=runs)

@bp.route('/assets/<int:asset_id>/post_due', methods=['POST'])
def asset_post_due(asset_id):
    as_of = request.form.get('as_of')
    try:
        as_of_d = datetime.strptime(as_of, '%Y-%m-%d').date()
    except Exception:
        flash('Invalid as-of date.', 'error')
        return redirect(url_for('registers.asset_detail', asset_id=asset_id))
    posted = dep_post_due(asset_id, as_of_d)
    flash(f'Posted {len(posted)} periods up to {as_of_d}.', 'success')
    return redirect(url_for('registers.asset_detail', asset_id=asset_id))

@bp.route('/assets/run/<int:run_id>/post', methods=['POST'])
def asset_run_post(run_id):
    txn_id = dep_post(run_id)
    flash(f'Posted depreciation as Txn {txn_id}.', 'success')
    r = DepreciationRun.query.get(run_id)
    return redirect(url_for('registers.asset_detail', asset_id=r.asset_id))

@bp.route('/assets/run/<int:run_id>/unpost', methods=['POST'])
def asset_run_unpost(run_id):
    ok = dep_unpost(run_id)
    if ok:
        flash('Unposted depreciation run.', 'success')
    else:
        flash('Run was not posted.', 'error')
    r = DepreciationRun.query.get(run_id)
    return redirect(url_for('registers.asset_detail', asset_id=r.asset_id))
