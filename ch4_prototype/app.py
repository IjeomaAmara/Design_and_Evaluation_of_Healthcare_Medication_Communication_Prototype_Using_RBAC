from flask import Flask, render_template, request, redirect, session, abort
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime
from functools import wraps
import os

app = Flask(__name__)
app.config['SECRET_KEY'] = 'secret'

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'prototype.db')

app.config['SQLALCHEMY_DATABASE_URI'] = f"sqlite:///{DB_PATH}"
db = SQLAlchemy(app)

# ---------------- MODELS ----------------

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50))
    password = db.Column(db.String(50))
    full_name = db.Column(db.String(100))
    role = db.Column(db.String(50))

    @property
    def permissions(self):
        ROLE_PERMISSIONS = {
            'Prescriber': ['dashboard.view', 'case.view', 'message.reply', 'medication.add'],
            'Pharmacist': ['dashboard.view', 'case.view', 'medication.approve'],
            'Nurse': ['dashboard.view', 'case.view'],
            'Administrator': ['dashboard.view', 'case.view', 'audit.view']
        }
        return ROLE_PERMISSIONS.get(self.role, [])


class Case(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    patient_alias = db.Column(db.String(100))
    date_of_birth = db.Column(db.String(20))
    address = db.Column(db.String(120))
    ward = db.Column(db.String(50))
    diagnosis = db.Column(db.String(100))
    risk_level = db.Column(db.String(20))
    allergies = db.Column(db.String(200))


class Medication(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.Integer, db.ForeignKey('case.id'))
    prescriber_id = db.Column(db.Integer, db.ForeignKey('user.id'))

    drug = db.Column(db.String(100))
    dosage = db.Column(db.String(100))
    status = db.Column(db.String(50), default='Pending')

    case = db.relationship('Case', backref='medications')
    prescriber = db.relationship('User')


class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.Integer, db.ForeignKey('case.id'))
    sender_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    receiver_id = db.Column(db.Integer, db.ForeignKey('user.id'))

    body = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    sender = db.relationship('User', foreign_keys=[sender_id])
    receiver = db.relationship('User', foreign_keys=[receiver_id])
    case = db.relationship('Case', backref='messages')


# ✅ NEW AUDIT MODEL
class AuditEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    username = db.Column(db.String(50))
    role = db.Column(db.String(50))
    action = db.Column(db.String(100))
    target = db.Column(db.String(200))
    outcome = db.Column(db.String(50))


# ---------------- AUTH HELPERS ----------------

def current_user():
    if 'user_id' in session:
        return User.query.get(session['user_id'])
    return None


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user():
            return redirect('/')
        return fn(*args, **kwargs)
    return wrapper


def permission_required(permission):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = current_user()

            ROLE_PERMISSIONS = {
                'Prescriber': ['case.view'],
                'Pharmacist': ['case.view'],
                'Nurse': ['case.view'],
                'Administrator': ['case.view', 'audit.view']
            }

            if permission not in ROLE_PERMISSIONS.get(user.role, []):
                abort(403)

            return fn(*args, **kwargs)
        return wrapper
    return decorator


@app.context_processor
def inject_user():
    return dict(current_user=current_user())


# ---------------- SETUP ----------------

with app.app_context():
    db.create_all()

    if not User.query.first():
        users = [
            User(username='prescriber1', password='123', full_name='Dr Okoye Sam', role='Prescriber'),
            User(username='pharmacist1', password='123', full_name='Cynthia Eze', role='Pharmacist'),
            User(username='nurse1', password='123', full_name='Esther Nwosu', role='Nurse'),
            User(username='admin1', password='123', full_name='System Admin', role='Administrator')
        ]
        db.session.add_all(users)

        db.session.add_all([
            Case(patient_alias='Chinedu Okafor', date_of_birth='1985-04-12',
                 address='12 Paisley Road, Glasgow', ward='Ward A',
                 diagnosis='Hypertension', risk_level='High', allergies='Penicillin'),

            Case(patient_alias='Aisha Bello', date_of_birth='1992-07-21',
                 address='45 Dundee Street, Edinburgh', ward='Ward B',
                 diagnosis='Asthma', risk_level='Medium', allergies='Dust')
        ])

        db.session.commit()


# ---------------- LOGIN ----------------

@app.route('/', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user = User.query.filter_by(
            username=request.form['username'],
            password=request.form['password']
        ).first()

        if user:
            session['user_id'] = user.id

            db.session.add(AuditEvent(
                username=user.username,
                role=user.role,
                action='Login',
                target='System',
                outcome='Success'
            ))
            db.session.commit()

            return redirect('/dashboard')

        else:
            db.session.add(AuditEvent(
                username=request.form['username'],
                role='Unknown',
                action='Login Attempt',
                target='System',
                outcome='Failed'
            ))
            db.session.commit()

    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    return redirect('/')


# ---------------- DASHBOARD ----------------

@app.route('/dashboard')
@login_required
def dashboard():
    search = request.args.get('search')

    if search:
        cases = Case.query.filter(
            (Case.patient_alias.ilike(f"%{search}%")) |
            (Case.date_of_birth.ilike(f"%{search}%")) |
            (Case.address.ilike(f"%{search}%"))
        ).all()
    else:
        cases = Case.query.all()

    return render_template('dashboard.html', cases=cases)


# ---------------- CASE VIEW ----------------

@app.route('/case/<int:id>')
@login_required
@permission_required('case.view')
def case_view(id):
    case = Case.query.get_or_404(id)
    user = current_user()

    medications = Medication.query.filter_by(case_id=id).all()
    messages = Message.query.filter_by(case_id=id).order_by(Message.created_at).all()

    db.session.add(AuditEvent(
        username=user.username,
        role=user.role,
        action='Viewed Case',
        target=f'Case {case.id}',
        outcome='Success'
    ))
    db.session.commit()

    users = User.query.all()

    return render_template(
        'case.html',
        case=case,
        users=users,
        medications=medications,
        messages=messages
    )


# ---------------- ADD MEDICATION ----------------

@app.route('/case/<int:id>/add_med', methods=['POST'])
@login_required
def add_med(id):
    user = current_user()

    med = Medication(
        case_id=id,
        prescriber_id=user.id,
        drug=request.form['drug'],
        dosage=request.form['dosage']
    )

    db.session.add(med)

    db.session.add(AuditEvent(
        username=user.username,
        role=user.role,
        action='Added Medication',
        target=med.drug,
        outcome='Pending'
    ))

    db.session.commit()
    return redirect(f'/case/{id}')


# ---------------- APPROVE / REJECT ----------------

@app.route('/med/<int:id>/approve')
@login_required
def approve_med(id):
    user = current_user()
    med = Medication.query.get(id)

    if med:
        med.status = 'Approved'

        db.session.add(AuditEvent(
            username=user.username,
            role=user.role,
            action='Approved Medication',
            target=med.drug,
            outcome='Approved'
        ))

        db.session.commit()

    return redirect(f'/case/{med.case_id}')


@app.route('/med/<int:id>/reject')
@login_required
def reject_med(id):
    user = current_user()
    med = Medication.query.get(id)

    if med:
        med.status = 'Rejected'

        db.session.add(AuditEvent(
            username=user.username,
            role=user.role,
            action='Rejected Medication',
            target=med.drug,
            outcome='Rejected'
        ))

        db.session.commit()

    return redirect(f'/case/{med.case_id}')


# ---------------- MESSAGES ----------------

@app.route('/case/<int:id>/message', methods=['POST'])
@login_required
def post_message(id):
    user = current_user()

    body = request.form.get('body')
    receiver_id = request.form.get('receiver_id')

    if body and receiver_id:
        msg = Message(
            case_id=id,
            sender_id=user.id,
            receiver_id=int(receiver_id),
            body=body
        )

        db.session.add(msg)

        db.session.add(AuditEvent(
            username=user.username,
            role=user.role,
            action='Sent Message',
            target=f'Case {id}',
            outcome='Success'
        ))

        db.session.commit()

    return redirect(f'/case/{id}')


# ---------------- AUDIT ----------------

@app.route('/audit')
@login_required
def audit_view():
    user = current_user()

    if user.role != 'Administrator':
        return redirect('/dashboard')

    events = AuditEvent.query.order_by(AuditEvent.timestamp.desc()).all()
    return render_template('audit.html', events=events)


# ---------------- RUN ----------------

if __name__ == '__main__':
    app.run(debug=True)