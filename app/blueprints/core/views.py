from flask import Blueprint, render_template, request, redirect, url_for, flash
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, date
from ...extensions import db
from ...models.accounting import Account, Transaction, TransactionLine

bp = Blueprint('core', __name__)

@bp.route('/transactions', methods=['GET','POST'])
def transactions():
    accounts = Account.query.order_by(Account.code).all()
    if request.method == 'POST':
        # Parse form
        t_date = request.form.get('date')
        description = request.form.get('description') or ''
        reference = request.form.get('reference') or ''

        try:
            dt = datetime.strptime(t_date, '%Y-%m-%d').date()
        except Exception:
            flash('Invalid date. Use YYYY-MM-DD.', 'error')
            return redirect(url_for('core.transactions'))

        # Collect lines
        line_accounts = request.form.getlist('line_account')
        line_memos = request.form.getlist('line_memo')
        line_currency = request.form.getlist('line_currency')
        line_amount_foreign = request.form.getlist('line_amount_foreign')
        line_fx = request.form.getlist('line_fx')
        line_amount_base = request.form.getlist('line_amount_base')

        lines = []
        TWO = Decimal('0.01')
        SIX = Decimal('0.000001')

        for i in range(len(line_accounts)):
            if not line_accounts[i]:
                continue
            acc_id = int(line_accounts[i])
            ccy = (line_currency[i] or 'GBP').upper()
            memo = line_memos[i] or ''

            amt_f = line_amount_foreign[i].strip()
            fx = line_fx[i].strip()
            amt_b = line_amount_base[i].strip()

            # compute base amount
            amount_foreign = Decimal(amt_f) if amt_f else None
            fx_rate = Decimal(fx) if fx else Decimal('1.0')
            if amt_b:
                amount_base = Decimal(amt_b).quantize(TWO, rounding=ROUND_HALF_UP)
            else:
                # infer from foreign * fx
                if amount_foreign is None:
                    flash('Provide either base or foreign amount for each line.', 'error')
                    return redirect(url_for('core.transactions'))
                amount_base = (amount_foreign * fx_rate).quantize(TWO, rounding=ROUND_HALF_UP)

            lines.append({
                "account_id": acc_id,
                "currency_code": ccy,
                "amount_foreign": float(amount_foreign) if amount_foreign is not None else None,
                "fx_rate_to_base": float(fx_rate),
                "amount_base": float(amount_base),
                "memo": memo
            })

        # Validate balancing (sum base must be 0.00)
        total = sum(Decimal(str(l["amount_base"])) for l in lines)
        if total.quantize(TWO) != Decimal('0.00'):
            flash(f'Entry not balanced. Sum in GBP = {total}', 'error')
            return redirect(url_for('core.transactions'))

        # Persist
        t = Transaction(date=dt, description=description, reference=reference)
        db.session.add(t)
        db.session.flush()  # get t.id
        for l in lines:
            db.session.add(TransactionLine(
                transaction_id=t.id,
                account_id=l["account_id"],
                amount_base=l["amount_base"],
                currency_code=l["currency_code"],
                amount_foreign=l["amount_foreign"],
                fx_rate_to_base=l["fx_rate_to_base"],
                memo=l["memo"]
            ))
        db.session.commit()
        flash('Journal posted.', 'success')
        return redirect(url_for('core.transactions'))

    # GET: show recent transactions
    txns = (Transaction.query
            .order_by(Transaction.date.desc(), Transaction.id.desc())
            .limit(20).all())
    # group lines
    txn_rows = []
    for t in txns:
        lines = TransactionLine.query.filter_by(transaction_id=t.id).all()
        txn_rows.append((t, lines))
    return render_template('core_transactions.html', accounts=accounts, txn_rows=txn_rows)

@bp.route('/accounts', methods=['GET','POST'])
def accounts():
    if request.method == 'POST':
        code = request.form.get('code','').strip()
        name = request.form.get('name','').strip()
        typ  = request.form.get('type','').strip().upper()

        if not code or not name or typ not in ('ASSET','LIABILITY','EQUITY','INCOME','EXPENSE'):
            flash('Provide code, name, and valid type.', 'error')
            return redirect(url_for('core.accounts'))

        if Account.query.filter_by(code=code).first():
            flash('Account code already exists.', 'error')
            return redirect(url_for('core.accounts'))

        db.session.add(Account(code=code, name=name, type=typ, default_currency='GBP'))
        db.session.commit()
        flash('Account created.', 'success')
        return redirect(url_for('core.accounts'))

    # GET
    accounts = Account.query.order_by(Account.type, Account.code).all()
    return render_template('core_accounts.html', accounts=accounts)


@bp.route('/accounts/<int:account_id>/edit', methods=['GET','POST'])
def account_edit(account_id):
    a = Account.query.get_or_404(account_id)
    if request.method == 'POST':
        code = request.form.get('code','').strip()
        name = request.form.get('name','').strip()
        typ = request.form.get('type','').strip().upper()
        if not code or not name or typ not in ('ASSET','LIABILITY','EQUITY','INCOME','EXPENSE'):
            flash('Provide code, name, and valid type.', 'error')
            return redirect(url_for('core.account_edit', account_id=account_id))
        # unique code check
        exists = Account.query.filter(Account.code==code, Account.id!=a.id).first()
        if exists:
            flash('Another account already uses that code.', 'error')
            return redirect(url_for('core.account_edit', account_id=account_id))
        a.code, a.name, a.type = code, name, typ
        db.session.commit()
        flash('Account updated.', 'success')
        return redirect(url_for('core.accounts'))
    return render_template('core_account_edit.html', a=a)

@bp.route('/accounts/<int:account_id>/toggle', methods=['POST'])
def account_toggle(account_id):
    a = Account.query.get_or_404(account_id)
    a.is_active = not a.is_active
    db.session.commit()
    flash(('Account activated.' if a.is_active else 'Account set inactive.'), 'success')
    return redirect(url_for('core.accounts'))

@bp.route('/accounts/<int:account_id>/delete', methods=['POST'])
def account_delete(account_id):
    a = Account.query.get_or_404(account_id)
    from ...models.accounting import TransactionLine
    used = TransactionLine.query.filter_by(account_id=a.id).count()
    if used > 0:
        flash('Cannot delete: account has transactions. Mark it inactive instead.', 'error')
        return redirect(url_for('core.accounts'))
    db.session.delete(a)
    db.session.commit()
    flash('Account deleted.', 'success')
    return redirect(url_for('core.accounts'))


from flask import send_file
import csv
from io import StringIO
from decimal import Decimal, ROUND_HALF_UP

@bp.route('/import/journals', methods=['GET','POST'])
def import_journals():
    from ...models.accounting import Account, Transaction, TransactionLine
    if request.method == 'POST':
        file = request.files.get('file')
        if not file or file.filename == '':
            flash('Please choose a CSV file.', 'error')
            return redirect(url_for('core.import_journals'))
        try:
            text = file.read().decode('utf-8-sig')
        except Exception:
            flash('Could not read file as UTF-8.', 'error')
            return redirect(url_for('core.import_journals'))

        # ✨ Add this block:
        lines = text.splitlines()
        if lines and lines[0].startswith('"') and lines[0].endswith('"'):
            if all((ln.startswith('"') and ln.endswith('"')) or ln == '' for ln in lines):
                lines = [ln[1:-1] if ln.startswith('"') and ln.endswith('"') else ln for ln in lines]
                text = "\n".join(lines)

        reader = csv.DictReader(StringIO(text))
        required_cols = {'batch','date','account_code'}
        if not required_cols.issubset(set([c.strip() for c in reader.fieldnames or []])):
            flash('CSV missing required columns: batch, date, account_code', 'error')
            return redirect(url_for('core.import_journals'))

        reader = csv.DictReader(StringIO(text))

        # Load accounts map
        acct_by_code = {a.code: a for a in Account.query.all()}

        # Group rows by batch
        groups = {}
        rows_list = []
        for i, row in enumerate(reader, start=2):  # header is row 1
            # normalize keys
            row = { (k or '').strip(): (v or '').strip() for k,v in row.items() }
            row['_rownum'] = i
            rows_list.append(row)
            b = row.get('batch','')
            if b not in groups:
                groups[b] = []
            groups[b].append(row)

        TWO = Decimal('0.01')
        SIX = Decimal('0.000001')
        created = []
        errors = []

        for batch, rows in groups.items():
            # Prepare a transaction per batch
            # Use first row for common fields
            common_date = rows[0].get('date','')
            reference = rows[0].get('reference','')
            description = rows[0].get('description','')

            # Validate date
            from datetime import datetime as _dt
            try:
                tdate = _dt.strptime(common_date, '%Y-%m-%d').date()
            except Exception:
                errors.append(f"Batch {batch}: invalid date '{common_date}'. Use YYYY-MM-DD.")
                continue

            # Build lines
            lines = []
            for r in rows:
                code = r.get('account_code','')
                acct = acct_by_code.get(code)
                if not acct:
                    errors.append(f"Batch {batch} row {r['_rownum']}: unknown account_code '{code}'.")
                    continue
                ccy = (r.get('currency_code') or 'GBP').upper()
                memo = r.get('memo') or ''
                amt_f = r.get('amount_foreign')
                fx = r.get('fx_rate')
                amt_b = r.get('amount_base')

                amount_foreign = Decimal(amt_f) if amt_f else None
                fx_rate = Decimal(fx) if fx else Decimal('1.0')
                if amt_b:
                    amount_base = Decimal(amt_b).quantize(TWO, rounding=ROUND_HALF_UP)
                else:
                    if amount_foreign is None:
                        errors.append(f"Batch {batch} row {r['_rownum']}: need amount_base or amount_foreign.")
                        continue
                    amount_base = (amount_foreign * fx_rate).quantize(TWO, rounding=ROUND_HALF_UP)

                lines.append({
                    "account_id": acct.id,
                    "currency_code": ccy,
                    "amount_foreign": float(amount_foreign) if amount_foreign is not None else None,
                    "fx_rate_to_base": float(fx_rate),
                    "amount_base": float(amount_base),
                    "memo": memo,
                })

            if any('Batch '+batch in e for e in errors):
                # skip posting this batch due to line-level errors
                continue

            # Validate balancing
            total = sum(Decimal(str(l['amount_base'])) for l in lines)
            if total.quantize(TWO) != Decimal('0.00'):
                errors.append(f"Batch {batch}: not balanced (Σ GBP = {total}).")
                continue

            # Post
            t = Transaction(date=tdate, description=description, reference=reference)
            db.session.add(t)
            db.session.flush()
            for l in lines:
                db.session.add(TransactionLine(
                    transaction_id=t.id,
                    account_id=l['account_id'],
                    amount_base=l['amount_base'],
                    currency_code=l['currency_code'],
                    amount_foreign=l['amount_foreign'],
                    fx_rate_to_base=l['fx_rate_to_base'],
                    memo=l['memo']
                ))
            db.session.commit()
            created.append(batch)

        if errors:
            for e in errors:
                flash(e, 'error')
        if created:
            flash(f"Imported batches: {', '.join(created)}", 'success')
        if not created and not errors:
            flash('No rows found.', 'error')
        return redirect(url_for('core.import_journals'))

    # GET: show template download link and instructions
    return render_template('core_import_journals.html')
