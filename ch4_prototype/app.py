from __future__ import annotations

import os
from datetime import datetime
from functools import wraps
from typing import Dict, List

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get('PROTOTYPE_DB', os.path.join(BASE_DIR, 'prototype.db'))

db = SQLAlchemy()

ROLE_PERMISSIONS: Dict[str, List[str]] = {
    'Prescriber': ['dashboard.view', 'case.view', 'message.reply', 'medication.propose'],
    'Pharmacist': ['dashboard.view', 'case.view', 'message.reply', 'medication.approve'],
    'Nurse': ['dashboard.view', 'case.view', 'message.reply', 'medication.acknowledge'],
    'Administrator': ['dashboard.view', 'case.view', 'audit.view'],
}


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    role = db.Column(db.String(40), nullable=False)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def permissions(self) -> List[str]:
        return ROLE_PERMISSIONS.get(self.role, [])


class Case(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    patient_alias = db.Column(db.String(40), nullable=False)
    nhs_reference = db.Column(db.String(40), nullable=False)
    ward = db.Column(db.String(60), nullable=False)
    diagnosis = db.Column(db.String(200), nullable=False)
    risk_level = db.Column(db.String(20), nullable=False)
    due_by = db.Column(db.String(40), nullable=False)
    current_medication = db.Column(db.Text, nullable=False)
    proposed_change = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(40), default='Awaiting review', nullable=False)


class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.Integer, db.ForeignKey('case.id'), nullable=False)
    sender_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    case = db.relationship('Case', backref=db.backref('messages', lazy=True, order_by='Message.created_at.asc()'))
    sender = db.relationship('User')


class AuditEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    username = db.Column(db.String(50), nullable=False)
    role = db.Column(db.String(40), nullable=False)
    action = db.Column(db.String(80), nullable=False)
    target = db.Column(db.String(120), nullable=False)
    outcome = db.Column(db.String(20), nullable=False)


def create_app() -> Flask:
    app = Flask(__name__)
    app.config['SECRET_KEY'] = 'academic-demo-secret-key'
    app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{DB_PATH}'
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    db.init_app(app)

    with app.app_context():
        db.create_all()
        seed_demo_data()

    def current_user() -> User | None:
        user_id = session.get('user_id')
        if not user_id:
            return None
        return db.session.get(User, user_id)

    def write_audit(user: User | None, action: str, target: str, outcome: str) -> None:
        username = user.username if user else 'anonymous'
        role = user.role if user else 'Unauthenticated'
        db.session.add(AuditEvent(username=username, role=role, action=action, target=target, outcome=outcome))
        db.session.commit()

    def login_required(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = current_user()
            if not user:
                return redirect(url_for('login'))
            return fn(*args, **kwargs)
        return wrapper

    def permission_required(permission: str):
        def decorator(fn):
            @wraps(fn)
            def wrapper(*args, **kwargs):
                user = current_user()
                if not user:
                    return redirect(url_for('login'))
                if permission not in user.permissions:
                    write_audit(user, f'deny:{permission}', request.path, 'blocked')
                    abort(403)
                return fn(*args, **kwargs)
            return wrapper
        return decorator

    @app.context_processor
    def inject_context():
        return {'current_user': current_user(), 'role_permissions': ROLE_PERMISSIONS}

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template('403.html'), 403

    @app.route('/')
    def home():
        return redirect(url_for('dashboard')) if session.get('user_id') else redirect(url_for('login'))

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        if request.method == 'POST':
            username = request.form.get('username', '').strip()
            password = request.form.get('password', '')
            user = User.query.filter_by(username=username).first()
            if user and user.check_password(password):
                session['user_id'] = user.id
                write_audit(user, 'login', '/login', 'success')
                return redirect(url_for('dashboard'))
            write_audit(None, 'login', '/login', 'failed')
            flash('Invalid credentials. Use one of the demonstration accounts shown on the page.')
        demo_accounts = User.query.order_by(User.role.asc()).all()
        return render_template('login.html', demo_accounts=demo_accounts)

    @app.route('/logout')
    @login_required
    def logout():
        user = current_user()
        write_audit(user, 'logout', '/logout', 'success')
        session.clear()
        return redirect(url_for('login'))

    @app.route('/dashboard')
    @login_required
    @permission_required('dashboard.view')
    def dashboard():
        user = current_user()
        cases = Case.query.order_by(Case.id.asc()).all()
        write_audit(user, 'view_dashboard', '/dashboard', 'success')
        return render_template('dashboard.html', cases=cases)

    @app.route('/case/<int:case_id>')
    @login_required
    @permission_required('case.view')
    def case_view(case_id: int):
        user = current_user()
        case = Case.query.get_or_404(case_id)
        write_audit(user, 'view_case', f'/case/{case_id}', 'success')
        return render_template('case.html', case=case)

    @app.route('/case/<int:case_id>/message', methods=['POST'])
    @login_required
    @permission_required('message.reply')
    def post_message(case_id: int):
        user = current_user()
        case = Case.query.get_or_404(case_id)
        body = request.form.get('body', '').strip()
        if body:
            db.session.add(Message(case=case, sender=user, body=body))
            db.session.commit()
            write_audit(user, 'reply_thread', f'/case/{case_id}', 'success')
        return redirect(url_for('case_view', case_id=case_id))

    @app.route('/case/<int:case_id>/propose', methods=['POST'])
    @login_required
    @permission_required('medication.propose')
    def propose_change(case_id: int):
        user = current_user()
        case = Case.query.get_or_404(case_id)
        new_change = request.form.get('proposed_change', '').strip()
        if new_change:
            case.proposed_change = new_change
            case.status = 'Awaiting pharmacy review'
            db.session.commit()
            write_audit(user, 'propose_change', f'/case/{case_id}', 'success')
        return redirect(url_for('case_view', case_id=case_id))

    @app.route('/case/<int:case_id>/approve', methods=['POST'])
    @login_required
    @permission_required('medication.approve')
    def approve_change(case_id: int):
        user = current_user()
        case = Case.query.get_or_404(case_id)
        case.status = 'Approved for discharge handover'
        db.session.commit()
        write_audit(user, 'approve_change', f'/case/{case_id}/approve', 'success')
        return redirect(url_for('case_view', case_id=case_id))

    @app.route('/case/<int:case_id>/acknowledge', methods=['POST'])
    @login_required
    @permission_required('medication.acknowledge')
    def acknowledge_change(case_id: int):
        user = current_user()
        Case.query.get_or_404(case_id)
        write_audit(user, 'acknowledge_change', f'/case/{case_id}', 'success')
        return redirect(url_for('case_view', case_id=case_id))

    @app.route('/audit')
    @login_required
    @permission_required('audit.view')
    def audit_view():
        user = current_user()
        events = AuditEvent.query.order_by(AuditEvent.timestamp.desc()).limit(50).all()
        write_audit(user, 'view_audit', '/audit', 'success')
        events = AuditEvent.query.order_by(AuditEvent.timestamp.desc()).limit(50).all()
        return render_template('audit.html', events=events)

    return app


def seed_demo_data() -> None:
    if User.query.first():
        return

    users = [
        User(username='prescriber1', full_name='Dr. Amara Okoye', role='Prescriber'),
        User(username='pharmacist1', full_name='Mr. Lewis Grant', role='Pharmacist'),
        User(username='nurse1', full_name='Ms. Adaeze Bello', role='Nurse'),
        User(username='admin1', full_name='Mrs. Imani Reid', role='Administrator'),
    ]
    for user in users:
        user.set_password('Password123!')
        db.session.add(user)

    demo_case = Case(
        patient_alias='Patient-A17',
        nhs_reference='NHS-SIM-240517',
        ward='Medical Ward A',
        diagnosis='Type 2 diabetes with infection risk',
        risk_level='High',
        due_by='2026-04-12 10:00',
        current_medication='Metformin 500mg BD; Co-amoxiclav 625mg TDS',
        proposed_change='Increase Metformin to 1g BD pending pharmacy review and monitor dizziness observations.',
        status='Awaiting review',
    )
    db.session.add(demo_case)
    db.session.commit()

    message_specs = [
        ('prescriber1', 'Initial medication clarification created during discharge planning. Please verify interaction risk and supply requirements.'),
        ('nurse1', 'Patient reports dizziness during morning round. Monitoring observations and awaiting pharmacy guidance.'),
        ('pharmacist1', 'Pharmacy review completed: no contraindication identified; counselling pack prepared.'),
    ]
    for username, body in message_specs:
        sender = User.query.filter_by(username=username).first()
        db.session.add(Message(case_id=demo_case.id, sender_id=sender.id, body=body))
    db.session.commit()


app = create_app()

if __name__ == '__main__':
    app.run(debug=True, port=5001)
