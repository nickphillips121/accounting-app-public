from flask import Blueprint, render_template
bp = Blueprint('admin', __name__)

@bp.route('/settings')
def settings():
    return render_template('admin_settings.html')

@bp.route('/backups')
def backups():
    return render_template('admin_backups.html')
