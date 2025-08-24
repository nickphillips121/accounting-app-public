from flask import Blueprint, render_template, redirect, url_for, request, flash
from werkzeug.security import check_password_hash
from flask_login import login_user, logout_user
from ...models.user import User
from ...extensions import db
bp = Blueprint('auth', __name__)

@bp.route('/login', methods=['GET','POST'])
def login():
    # TODO: implement real auth
    if request.method == 'POST':
        username = request.form.get('username','').strip()
        password = request.form.get('password','')
        user = User.query.filter_by(username=username).first()
        if user and check_password_hash(user.password_hash, password):
            login_user(user)
            return redirect(url_for('core.transactions'))
        flash('Invalid credentials', 'error')
        return redirect(url_for('auth.login'))
    return render_template('auth_login.html')

@bp.route('/logout')
def logout():
    logout_user()
    return redirect(url_for('auth.login'))
