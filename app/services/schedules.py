from datetime import date
from calendar import monthrange
from decimal import Decimal, ROUND_HALF_UP
from ..extensions import db
from ..models.schedules import Schedule, ScheduleLine
from ..models.accounting import Transaction, TransactionLine

TWO = Decimal('0.01')

def _month_ends_between(start: date, end: date):
    # Generate a list of month-end dates inclusive between start and end
    items = []
    cur_y, cur_m = start.year, start.month
    while True:
        last_day = monthrange(cur_y, cur_m)[1]
        d = date(cur_y, cur_m, last_day)
        if d < start:
            # if start is after month end (e.g., mid-month start), move to next month
            if cur_m == 12:
                cur_y, cur_m = cur_y+1, 1
            else:
                cur_m += 1
            continue
        items.append(d)
        if d >= end:
            break
        if cur_m == 12:
            cur_y, cur_m = cur_y+1, 1
        else:
            cur_m += 1
    return items

def build_schedule_lines(schedule: Schedule):
    """Create (or rebuild) evenly spread monthly lines for the schedule date range.
    Adjust the final line to make the sum match total_amount_base (rounding).
    """
    # clear existing unposted lines (we'll rebuild all if none posted)
    existing_posted = ScheduleLine.query.filter_by(schedule_id=schedule.id, posted_transaction_id=None).count()
    # we rebuild all unposted; posted ones are left intact (user can unpost individually)
    # compute dates
    dates = _month_ends_between(schedule.start_date, schedule.end_date)
    n = len(dates)
    if n <= 0:
        return 0
    total = Decimal(str(schedule.total_amount_base))
    per = (total / n).quantize(TWO)
    amounts = [per for _ in range(n)]
    # adjust final line for rounding differences
    diff = total - sum(amounts)
    amounts[-1] = (amounts[-1] + diff).quantize(TWO)

    # create missing lines for those dates if not already present
    created = 0
    for d, amt in zip(dates, amounts):
        line = ScheduleLine.query.filter_by(schedule_id=schedule.id, date=d).first()
        if line is None:
            line = ScheduleLine(schedule_id=schedule.id, date=d, amount_base=float(amt))
            db.session.add(line); created += 1
        else:
            # only update amount if not posted
            if line.posted_transaction_id is None:
                line.amount_base = float(amt)
    db.session.commit()
    return created

def post_line(line_id: int):
    line = ScheduleLine.query.get(line_id)
    assert line, "Schedule line not found"
    sch = Schedule.query.get(line.schedule_id)
    assert sch, "Schedule not found"
    if line.posted_transaction_id:
        return line.posted_transaction_id  # already posted

    amt = Decimal(str(line.amount_base)).quantize(TWO)
    desc = f"{sch.type.title()} schedule '{sch.name}'"
    ref = f"SCH-{sch.id}-{line.id}"
    # Create GL transaction: Dr debit_account, Cr credit_account per schedule
    txn = Transaction(date=line.date, description=desc, reference=ref)
    db.session.add(txn); db.session.flush()

    db.session.add(TransactionLine(
        transaction_id=txn.id, account_id=sch.debit_account_id,
        amount_base=float(amt), currency_code='GBP', amount_foreign=None, fx_rate_to_base=1.0,
        memo=f"{sch.type} posting"
    ))
    db.session.add(TransactionLine(
        transaction_id=txn.id, account_id=sch.credit_account_id,
        amount_base=float(-amt), currency_code='GBP', amount_foreign=None, fx_rate_to_base=1.0,
        memo=f"{sch.type} posting"
    ))
    db.session.flush()
    line.posted_transaction_id = txn.id
    db.session.commit()
    return txn.id

def unpost_line(line_id: int):
    line = ScheduleLine.query.get(line_id)
    assert line, "Schedule line not found"
    if not line.posted_transaction_id:
        return False
    txn_id = line.posted_transaction_id
    # Delete the transaction and clear link
    txn = Transaction.query.get(txn_id)
    if txn:
        # delete its lines first
        from ..models.accounting import TransactionLine as TL
        TL.query.filter_by(transaction_id=txn.id).delete()
        db.session.delete(txn)
    line.posted_transaction_id = None
    db.session.commit()
    return True

def post_due_to_date(schedule_id: int, as_of: date):
    sch = Schedule.query.get(schedule_id)
    assert sch, "Schedule not found"
    build_schedule_lines(sch)
    lines = ScheduleLine.query.filter(
        ScheduleLine.schedule_id==sch.id,
        ScheduleLine.date<=as_of
    ).order_by(ScheduleLine.date).all()
    posted = []
    for ln in lines:
        if ln.posted_transaction_id is None:
            txn_id = post_line(ln.id)
            posted.append((ln.id, txn_id))
    return posted
