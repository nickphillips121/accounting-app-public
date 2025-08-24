from flask import Blueprint, render_template, request, redirect, url_for, flash
from ...extensions import db
from ...models.reporting import ReportCategory
from ...models.accounting import Account

bp = Blueprint('report_categories', __name__)

@bp.route('/settings/report-categories')
def list_categories():
    cats = ReportCategory.query.order_by(ReportCategory.statement, ReportCategory.section_order, ReportCategory.code).all()
    return render_template('report_categories_list.html', cats=cats)

@bp.route('/settings/report-categories/new', methods=['GET','POST'])
@bp.route('/settings/report-categories/<int:cat_id>/edit', methods=['GET','POST'])
def edit_category(cat_id=None):
    cat = ReportCategory.query.get(cat_id) if cat_id else ReportCategory(statement='BS')
    if request.method == 'GET':
        return render_template('report_categories_edit.html', cat=cat)
    cat.code = (request.form.get('code') or '').strip()
    cat.name = (request.form.get('name') or '').strip()
    cat.statement = (request.form.get('statement') or 'BS').strip().upper()
    cat.section_order = int(request.form.get('section_order') or 0)
    cat.is_active = bool(request.form.get('is_active'))
    if not cat.code or not cat.name or cat.statement not in ('BS','PL'):
        flash('Code, Name, and Statement (BS/PL) are required.', 'error')
        return render_template('report_categories_edit.html', cat=cat)
    db.session.add(cat); db.session.commit()
    return redirect(url_for('report_categories.list_categories'))

@bp.route('/settings/report-categories/assign', methods=['GET','POST'])
def assign_categories():
    cats_bs = ReportCategory.query.filter_by(statement='BS', is_active=True).order_by(ReportCategory.section_order, ReportCategory.code).all()
    cats_pl = ReportCategory.query.filter_by(statement='PL', is_active=True).order_by(ReportCategory.section_order, ReportCategory.code).all()
    cat_choices = {c.id: f"{c.statement} | {c.code} — {c.name}" for c in cats_bs + cats_pl}

    accounts = Account.query.order_by(Account.code).all()

    if request.method == 'POST':
        updated = 0
        for acc in accounts:
            key = f'acc_{acc.id}_cat'
            val = request.form.get(key)
            if val is not None:
                new_id = int(val) if val else None
                if acc.report_category_id != new_id:
                    acc.report_category_id = new_id
                    updated += 1
        if updated:
            db.session.commit()
            flash(f'Updated {updated} accounts.', 'success')
        return redirect(url_for('report_categories.assign_categories'))

    return render_template('report_categories_assign.html',
                           accounts=accounts, cat_choices=cat_choices)
