"""GoatCare - Flask application. Existing authentication and herd workflows retained."""
import os, re, math, secrets, sqlite3
from datetime import date, datetime, timedelta
from functools import wraps
from io import BytesIO
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from dotenv import load_dotenv
load_dotenv()
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for, make_response
from werkzeug.security import check_password_hash, generate_password_hash
from database import close_db, get_db, init_db, DATABASE_PATH
app = Flask(__name__)
secret_key = os.environ.get('SECRET_KEY', '').strip()
if len(secret_key) < 32 or secret_key == 'replace-with-a-long-random-secret':
    raise RuntimeError('Configure a private SECRET_KEY of at least 32 characters in .env before starting GoatCare.')
app.config.update(SECRET_KEY=secret_key, SESSION_COOKIE_HTTPONLY=True,
                  SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=os.environ.get('COOKIE_SECURE') == '1',
                  PERMANENT_SESSION_LIFETIME=timedelta(days=7), MAX_CONTENT_LENGTH=8*1024*1024)
app.teardown_appcontext(close_db)
init_db()

# Additive migrations keep existing SQLite data intact.
def migrate_db():
    db = sqlite3.connect(DATABASE_PATH)
    db.execute('PRAGMA foreign_keys=ON')
    cols = {r[1] for r in db.execute('PRAGMA table_info(invoices)')}
    if 'amount_paid' not in cols: db.execute('ALTER TABLE invoices ADD COLUMN amount_paid REAL NOT NULL DEFAULT 0')
    if 'updated_at' not in cols: db.execute('ALTER TABLE invoices ADD COLUMN updated_at TEXT')
    db.execute("UPDATE invoices SET amount_paid=grand_total WHERE payment_status='Paid' AND amount_paid=0")
    db.execute('''CREATE TABLE IF NOT EXISTS user_settings (
        user_id INTEGER PRIMARY KEY, farm_name TEXT, owner_name TEXT, contact_number TEXT,
        email TEXT, address TEXT, gst_enabled INTEGER NOT NULL DEFAULT 0,
        gst_percent REAL NOT NULL DEFAULT 0, currency TEXT NOT NULL DEFAULT 'INR',
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE)''')
    db.commit(); db.close()
migrate_db()

@app.before_request
def load_user_and_check_csrf():
    g.user = None
    uid = session.get('user_id')
    if uid is not None:
        g.user = get_db().execute('SELECT id,username,email,full_name,farm_name FROM users WHERE id=?',(uid,)).fetchone()
        if g.user is None: session.clear()
    if request.method == 'POST':
        token = session.get('csrf_token')
        if not token or not secrets.compare_digest(token, request.form.get('csrf_token','')): abort(400)

@app.context_processor
def inject_globals():
    if 'csrf_token' not in session: session['csrf_token'] = secrets.token_hex(32)
    unread = 0
    if getattr(g,'user',None):
        unread = get_db().execute('SELECT COUNT(*) FROM notifications WHERE user_id=? AND is_read=0',(g.user['id'],)).fetchone()[0]
    return {'csrf_token':session['csrf_token'], 'unread_notifications':unread}

def login_required(fn):
    @wraps(fn)
    def wrapped(*a,**kw):
        if g.user is None:
            flash('Please log in to continue.','warning'); return redirect(url_for('login'))
        return fn(*a,**kw)
    return wrapped

USERNAME_PATTERN=re.compile(r'^[A-Za-z0-9_]{3,30}$')
EMAIL_PATTERN=re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
GENDERS=['Male','Female']
HEALTH_STATUSES=['Healthy','Under Observation','Under Treatment','Sick','Recovering']
COMMON_BREEDS=['Beetal','Jamunapari','Sirohi','Osmanabadi','Barbari','Boer','Black Bengal','Malabari','Tellicherry','Kanni Adu','Cross-breed']

def parse_date(value):
    try: return datetime.strptime(value,'%Y-%m-%d').date()
    except (ValueError,TypeError): return None

def month_start(months_ago=0):
    index = date.today().year * 12 + date.today().month - 1 - months_ago
    year, month = divmod(index, 12)
    return date(year, month + 1, 1)

def money(value):
    try: return Decimal(str(value or '0')).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
    except (InvalidOperation,ValueError): raise ValueError('Enter a valid monetary amount.')

def owner_goat(goat_id):
    row=get_db().execute('SELECT * FROM goats WHERE id=? AND user_id=?',(goat_id,g.user['id'])).fetchone()
    if row is None: abort(404)
    return row

def owner_record(table, record_id):
    if table not in ('deworming_records','vaccination_records','invoices'): raise ValueError('Invalid table')
    row=get_db().execute(f'SELECT * FROM {table} WHERE id=? AND user_id=?',(record_id,g.user['id'])).fetchone()
    if row is None: abort(404)
    return row

def get_goats(): return get_db().execute('SELECT id,goat_code,name FROM goats WHERE user_id=? ORDER BY goat_code',(g.user['id'],)).fetchall()

def treatment_status(due, completed=0):
    if completed: return 'Completed'
    d=parse_date(due)
    if not d: return 'Scheduled'
    delta=(d-date.today()).days
    return 'Overdue' if delta<0 else ('Due today' if delta==0 else ('Upcoming' if delta<=30 else 'Scheduled'))

@app.template_filter('goat_age')
def goat_age(dob):
    d=parse_date(dob)
    if not d:return '—'
    m=max(0,(date.today().year-d.year)*12+date.today().month-d.month-(date.today().day<d.day)); y,r=divmod(m,12)
    return f'{y} yr {r} mo' if y and r else (f'{y} yr' if y else f'{r} mo')
@app.template_filter('rupees')
def rupees(v): return '—' if v is None or v=='' else f'₹{float(v):,.2f}'
@app.template_filter('nice_date')
def nice_date(v):
    d=parse_date(v); return d.strftime('%d %b %Y') if d else '—'

@app.route('/')
def index(): return redirect(url_for('dashboard' if g.user else 'login'))

@app.route('/register',methods=['GET','POST'])
def register():
    if g.user:return redirect(url_for('dashboard'))
    form={}
    if request.method=='POST':
        full=request.form.get('full_name','').strip(); farm=request.form.get('farm_name','').strip(); username=request.form.get('username','').strip(); email=request.form.get('email','').strip().lower(); pw=request.form.get('password',''); confirm=request.form.get('confirm_password','')
        form={'full_name':full,'farm_name':farm,'username':username,'email':email}; errors=[]
        if len(full)<2 or len(full)>80:errors.append('Full name must be between 2 and 80 characters.')
        if not USERNAME_PATTERN.fullmatch(username):errors.append('Username must be 3-30 characters: letters, numbers and underscores only.')
        if not EMAIL_PATTERN.fullmatch(email) or len(email)>120:errors.append('Enter a valid email address.')
        if len(pw)<8 or len(pw)>128 or not re.search(r'[A-Za-z]',pw) or not re.search(r'\d',pw):errors.append('Password must be 8-128 characters and contain a letter and a number.')
        if pw!=confirm:errors.append('Passwords do not match.')
        if len(farm)>80:errors.append('Farm name is too long.')
        db=get_db()
        if not errors and db.execute('SELECT 1 FROM users WHERE lower(username)=lower(?) OR email=?',(username,email)).fetchone():errors.append('Username or email is already registered.')
        if not errors:
            try:
                db.execute('INSERT INTO users(username,email,password_hash,full_name,farm_name) VALUES(?,?,?,?,?)',(username,email,generate_password_hash(pw),full,farm or None)); db.commit()
                flash('Account created successfully. Please log in.','success'); return redirect(url_for('login'))
            except sqlite3.IntegrityError: errors.append('Username or email is already registered.')
        for e in errors:flash(e,'error')
    return render_template('register.html',form=form)

@app.route('/login',methods=['GET','POST'])
def login():
    if g.user:return redirect(url_for('dashboard'))
    identifier=''
    if request.method=='POST':
        identifier=request.form.get('identifier','').strip(); password=request.form.get('password','')
        user=get_db().execute('SELECT id,password_hash FROM users WHERE lower(username)=lower(?) OR email=?',(identifier,identifier.lower())).fetchone() if identifier and password else None
        if user is None or not check_password_hash(user['password_hash'],password):flash('Invalid username/email or password.','error')
        else:
            session.clear(); session.permanent=True; session['user_id']=user['id']; session['csrf_token']=secrets.token_hex(32); flash('Welcome back!','success'); return redirect(url_for('dashboard'))
    return render_template('login.html',identifier=identifier)

@app.route('/logout',methods=['POST'])
@login_required
def logout():session.clear();flash('You have been logged out.','success');return redirect(url_for('login'))

# Goat management - existing routes and generated IDs retained.
def validate_goat(form):
    data={k:form.get(k,'').strip() for k in ['name','breed','gender','date_of_birth','weight','color','purchase_date','purchase_price','health_status','notes']}; errors=[]; today=date.today()
    if not data['name'] or len(data['name'])>60:errors.append('Goat name is required (maximum 60 characters).')
    if not data['breed'] or len(data['breed'])>60:errors.append('Breed is required (maximum 60 characters).')
    if data['gender'] not in GENDERS:errors.append('Select a valid gender.')
    for field,label in [('date_of_birth','Date of birth'),('purchase_date','Purchase date')]:
        if data[field] and (not parse_date(data[field]) or parse_date(data[field])>today):errors.append(f'{label} must be a valid date no later than today.')
    for field,label,maximum in [('weight','Weight',300),('purchase_price','Purchase price',10000000)]:
        if data[field]:
            try:n=float(data[field]); assert math.isfinite(n) and n>=(0.1 if field=='weight' else 0) and n<=maximum
            except Exception:errors.append(f'{label} must be a valid number.')
    if data['health_status'] not in HEALTH_STATUSES:errors.append('Select a valid health status.')
    if len(data['color'])>40 or len(data['notes'])>500:errors.append('Color or notes exceed the allowed length.')
    return data,errors

def goat_values(d):return (d['name'],d['breed'],d['gender'],d['date_of_birth'] or None,float(d['weight']) if d['weight'] else None,d['color'] or None,d['purchase_date'] or None,float(d['purchase_price']) if d['purchase_price'] else None,d['health_status'],d['notes'] or None)
def next_goat_code(db,uid):
    n=db.execute('SELECT MAX(CAST(SUBSTR(goat_code,3) AS INTEGER)) FROM goats WHERE user_id=?',(uid,)).fetchone()[0] or 0
    return f'G-{n+1:04d}'

@app.route('/goats')
@login_required
def goats():
    db=get_db(); q=request.args.get('q','').strip(); breed=request.args.get('breed','').strip(); gender=request.args.get('gender','').strip(); sql='SELECT * FROM goats WHERE user_id=?'; args=[g.user['id']]
    if q:sql+=' AND (goat_code LIKE ? OR name LIKE ?)';args += [f'%{q}%',f'%{q}%']
    if breed:sql+=' AND breed=?';args.append(breed)
    if gender in GENDERS:sql+=' AND gender=?';args.append(gender)
    rows=db.execute(sql+' ORDER BY goat_code',args).fetchall(); breeds=[r[0] for r in db.execute('SELECT DISTINCT breed FROM goats WHERE user_id=? ORDER BY breed',(g.user['id'],))]
    total=db.execute('SELECT COUNT(*) FROM goats WHERE user_id=?',(g.user['id'],)).fetchone()[0]
    return render_template('goats.html',goat_rows=rows,breeds=breeds,total_goats=total,search=q,breed=breed,gender=gender)

@app.route('/goats/add',methods=['GET','POST'])
@login_required
def add_goat():
    data={}
    if request.method=='POST':
        data,errors=validate_goat(request.form)
        if not errors:
            db=get_db(); code=next_goat_code(db,g.user['id'])
            try:db.execute('INSERT INTO goats(user_id,goat_code,name,breed,gender,date_of_birth,weight,color,purchase_date,purchase_price,health_status,notes) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(g.user['id'],code)+goat_values(data));db.commit();flash(f"Goat {data['name']} added with ID {code}.",'success');return redirect(url_for('goats'))
            except sqlite3.IntegrityError:errors.append('Could not save the goat.')
        for e in errors:flash(e,'error')
    return render_template('add_goat.html',goat=data,editing=False,goat_code=None,goat_id=None,breeds=COMMON_BREEDS,health_statuses=HEALTH_STATUSES,today=date.today().isoformat())

@app.route('/goats/<int:goat_id>')
@login_required
def goat_detail(goat_id):
    goat=owner_goat(goat_id);db=get_db();dw=db.execute('SELECT * FROM deworming_records WHERE goat_id=? AND user_id=? ORDER BY treatment_date DESC',(goat_id,g.user['id'])).fetchall();vx=db.execute('SELECT * FROM vaccination_records WHERE goat_id=? AND user_id=? ORDER BY vaccination_date DESC',(goat_id,g.user['id'])).fetchall()
    return render_template('goat_detail.html',goat=goat,deworming=dw,vaccinations=vx)

@app.route('/goats/<int:goat_id>/edit',methods=['GET','POST'])
@login_required
def edit_goat(goat_id):
    row=owner_goat(goat_id);data={k:row[k] or '' for k in ['name','breed','gender','date_of_birth','weight','color','purchase_date','purchase_price','health_status','notes']}
    if request.method=='POST':
        data,errors=validate_goat(request.form)
        if not errors:get_db().execute('UPDATE goats SET name=?,breed=?,gender=?,date_of_birth=?,weight=?,color=?,purchase_date=?,purchase_price=?,health_status=?,notes=? WHERE id=? AND user_id=?',goat_values(data)+(goat_id,g.user['id']));get_db().commit();flash('Goat updated.','success');return redirect(url_for('goat_detail',goat_id=goat_id))
        for e in errors:flash(e,'error')
    return render_template('add_goat.html',goat=data,editing=True,goat_code=row['goat_code'],goat_id=goat_id,breeds=COMMON_BREEDS,health_statuses=HEALTH_STATUSES,today=date.today().isoformat())

@app.route('/goats/<int:goat_id>/delete',methods=['POST'])
@login_required
def delete_goat(goat_id):
    goat=owner_goat(goat_id);db=get_db();db.execute('DELETE FROM goats WHERE id=? AND user_id=?',(goat_id,g.user['id']));db.commit();flash(f"{goat['name']} ({goat['goat_code']}) deleted.",'success');return redirect(url_for('goats'))

# Shared treatment CRUD.
def treatment_module(kind):
    if kind=='deworming':return ('deworming_records','medicine_name','treatment_date','Deworming','Medicine name','/deworming')
    return ('vaccination_records','vaccine_name','vaccination_date','Vaccination','Vaccine name','/vaccinations')
def treatment_list(kind):
    table,namecol,datecol,label,name_label,path=treatment_module(kind);db=get_db();refresh_notifications(g.user['id']);q=request.args.get('q','').strip();status=request.args.get('status','')
    rows=db.execute(f'''SELECT r.*,g.name goat_name,g.goat_code FROM {table} r JOIN goats g ON g.id=r.goat_id WHERE r.user_id=? AND g.user_id=? ORDER BY r.{datecol} DESC,r.id DESC''',(g.user['id'],g.user['id'])).fetchall()
    data=[]
    for r in rows:
        item=dict(r);item['status']=treatment_status(r['next_due_date'],r['completed']); item['remaining_days']=((parse_date(r['next_due_date'])-date.today()).days if parse_date(r['next_due_date']) else None);
        if q and q.lower() not in (str(r[namecol])+str(r['goat_name'])+str(r['goat_code'])).lower():continue
        if status and item['status']!=status:continue
        data.append(item)
    return render_template('records.html',kind=kind,label=label,rows=data,goats=get_goats(),q=q,status=status)
def treatment_form(kind,record_id=None):
    table,namecol,datecol,label,name_label,path=treatment_module(kind);db=get_db();row=owner_record(table,record_id) if record_id else None
    fields=[('goat_id','Goat','select'),(namecol,name_label,'text'),(datecol,'Treatment date' if kind=='deworming' else 'Vaccination date','date'),('next_due_date','Next due date','date'),('dosage','Dosage' if kind=='deworming' else 'Dose / route','text'),('batch_number','Batch number','text') if kind=='vaccination' else ('veterinarian','Veterinarian','text'),('veterinarian','Veterinarian','text'),('notes','Notes','textarea')]
    if request.method=='POST':
        goat_id=request.form.get('goat_id','');goat= db.execute('SELECT id FROM goats WHERE id=? AND user_id=?',(goat_id,g.user['id'])).fetchone();name=request.form.get(namecol,'').strip();dt=request.form.get(datecol,'');due=request.form.get('next_due_date','').strip();errors=[]
        if not goat:errors.append('Select one of your registered goats.')
        if not name or len(name)>100:errors.append(f'{name_label} is required (maximum 100 characters).')
        if not parse_date(dt) or parse_date(dt)>date.today():errors.append('Enter a valid date no later than today.')
        if due and not parse_date(due):errors.append('Next due date must be a valid date.')
        elif due and parse_date(dt) and parse_date(due)<parse_date(dt):errors.append('Next due date cannot precede the treatment date.')
        if len(request.form.get('veterinarian','').strip())>100 or len(request.form.get('notes','').strip())>1000:errors.append('Veterinarian or notes field is too long.')
        if kind=='deworming' and len(request.form.get('dosage','').strip())>100:errors.append('Dosage is too long.')
        if kind=='vaccination' and len(request.form.get('batch_number','').strip())>80:errors.append('Batch number is too long.')
        if not errors:
            cols=['user_id','goat_id',namecol,datecol,'next_due_date','veterinarian','notes'];vals=[g.user['id'],goat_id,name,dt,due or None,request.form.get('veterinarian','').strip() or None,request.form.get('notes','').strip() or None]
            if kind=='deworming':cols.insert(5,'dosage');vals.insert(5,request.form.get('dosage','').strip() or None)
            else:cols.insert(5,'batch_number');vals.insert(5,request.form.get('batch_number','').strip() or None)
            if row:
                assignments=','.join(c+'=?' for c in cols[1:]);db.execute(f'UPDATE {table} SET {assignments} WHERE id=? AND user_id=?',vals[1:]+[record_id,g.user['id']])
            else:db.execute(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",vals)
            db.commit();flash(f'{label} record saved.','success');return redirect(path)
        for e in errors:flash(e,'error')
        row={k:request.form.get(k,'') for k in request.form}
    return render_template('record_form.html',kind=kind,label=label,row=row,fields=fields,goats=get_goats(),today=date.today().isoformat(),editing=bool(record_id))

@app.route('/deworming')
@login_required
def deworming():return treatment_list('deworming')
@app.route('/vaccinations')
@login_required
def vaccinations():return treatment_list('vaccination')
@app.route('/deworming/add',methods=['GET','POST'])
@login_required
def add_deworming():return treatment_form('deworming')
@app.route('/vaccinations/add',methods=['GET','POST'])
@login_required
def add_vaccination():return treatment_form('vaccination')
@app.route('/deworming/<int:record_id>/edit',methods=['GET','POST'])
@login_required
def edit_deworming(record_id):return treatment_form('deworming',record_id)
@app.route('/vaccinations/<int:record_id>/edit',methods=['GET','POST'])
@login_required
def edit_vaccination(record_id):return treatment_form('vaccination',record_id)
@app.route('/<kind>/<int:record_id>/delete',methods=['POST'])
@login_required
def delete_treatment(kind,record_id):
    if kind not in ('deworming','vaccinations'):abort(404)
    table='deworming_records' if kind=='deworming' else 'vaccination_records';owner_record(table,record_id);db=get_db();db.execute(f'DELETE FROM {table} WHERE id=? AND user_id=?',(record_id,g.user['id']));db.commit();flash('Treatment record deleted.','success');return redirect(url_for(kind))
@app.route('/<kind>/<int:record_id>/complete',methods=['POST'])
@login_required
def complete_treatment(kind,record_id):
    if kind not in ('deworming','vaccinations'):abort(404)
    table='deworming_records' if kind=='deworming' else 'vaccination_records';owner_record(table,record_id);db=get_db();db.execute(f'UPDATE {table} SET completed=1 WHERE id=? AND user_id=?',(record_id,g.user['id']));db.commit();flash('Record marked completed.','success');return redirect(url_for(kind))

# Reminders are derived from treatment due dates; notifications are persisted and deduplicated.
def refresh_notifications(uid):
    db=get_db();today=date.today().isoformat();
    for table,kind,dtcol,namecol in [('deworming_records','deworming','next_due_date','medicine_name'),('vaccination_records','vaccination','next_due_date','vaccine_name')]:
        cutoff=(date.today()+timedelta(days=30)).isoformat()
        # Remove stale alerts when a treatment is completed, deleted or rescheduled.
        db.execute(f"DELETE FROM notifications WHERE user_id=? AND record_type=? AND record_id NOT IN (SELECT id FROM {table} WHERE user_id=? AND completed=0 AND {dtcol} IS NOT NULL AND {dtcol}<=?)",(uid,kind,uid,cutoff))
        rows=db.execute(f'''SELECT r.id,r.goat_id,r.{dtcol} due,r.{namecol} item,g.name goat FROM {table} r JOIN goats g ON g.id=r.goat_id WHERE r.user_id=? AND r.completed=0 AND r.{dtcol} IS NOT NULL AND r.{dtcol}<=?''',(uid,cutoff)).fetchall()
        for r in rows:
            due=parse_date(r['due'])
            if due is None: continue
            level='danger' if due<date.today() else ('warning' if due==date.today() else 'info')
            message=f"{kind.title()} due {due.strftime('%d %b %Y')} for {r['goat']} — {r['item']}"
            db.execute('DELETE FROM notifications WHERE user_id=? AND record_type=? AND record_id=? AND message<>?',(uid,kind,r['id'],message))
            exists=db.execute('SELECT id FROM notifications WHERE user_id=? AND record_type=? AND record_id=? AND message=?',(uid,kind,r['id'],message)).fetchone()
            if not exists:db.execute('INSERT INTO notifications(user_id,goat_id,record_type,record_id,message,level) VALUES(?,?,?,?,?,?)',(uid,r['goat_id'],kind,r['id'],message,level))
    db.commit()
@app.route('/reminders')
@login_required
def reminders():
    refresh_notifications(g.user['id']);db=get_db();rows=db.execute('SELECT * FROM notifications WHERE user_id=? ORDER BY is_read,created_at DESC,id DESC',(g.user['id'],)).fetchall();return render_template('reminders.html',rows=rows)
@app.route('/notifications/read',methods=['POST'])
@login_required
def mark_notifications_read():
    get_db().execute('UPDATE notifications SET is_read=1 WHERE user_id=?',(g.user['id'],));get_db().commit();flash('Notifications marked as read.','success');return redirect(url_for('reminders'))

# Billing.
def invoice_totals(items,discount,gst):
    subtotal=Decimal('0.00')
    for desc,qty,price in items:
        subtotal+=(Decimal(str(qty))*Decimal(str(price))).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
    disc=money(discount);rate=Decimal(str(gst));
    if disc<0 or disc>subtotal:raise ValueError('Discount must be between ₹0 and the subtotal.')
    if rate<0 or rate>100:raise ValueError('GST must be between 0% and 100%.')
    taxable=subtotal-disc;tax=(taxable*rate/Decimal('100')).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
    return subtotal,disc,tax,(taxable+tax).quantize(Decimal('0.01'))
def invoice_form_data(form):
    descriptions=form.getlist('description[]');quantities=form.getlist('quantity[]');prices=form.getlist('unit_price[]');items=[]
    if not (len(descriptions)==len(quantities)==len(prices)):raise ValueError('Invoice line item fields are incomplete.')
    for d,q,p in zip(descriptions,quantities,prices):
        d=d.strip()
        if not d and not q and not p:continue
        try:qty=Decimal(q);price=money(p)
        except Exception:raise ValueError('Each line item needs a description, valid quantity and unit price.')
        if not d or len(d)>160 or qty<=0 or qty>100000 or price<0 or price>Decimal('1000000000'):raise ValueError('Line items need a description, positive quantity and unit price up to ₹1,000,000,000.')
        items.append((d,qty,price))
    if not items:raise ValueError('Add at least one invoice line item.')
    if len(items)>100:raise ValueError('An invoice can contain at most 100 line items.')
    return items
@app.route('/invoices')
@login_required
def invoices():
    q=request.args.get('q','').strip();status=request.args.get('status','');sql='SELECT * FROM invoices WHERE user_id=?';args=[g.user['id']]
    if q:sql+=' AND (invoice_number LIKE ? OR customer_name LIKE ?)';args += [f'%{q}%',f'%{q}%']
    if status in ('Paid','Unpaid','Partially Paid'):sql+=' AND payment_status=?';args.append(status)
    rows=get_db().execute(sql+' ORDER BY invoice_date DESC,id DESC',args).fetchall();return render_template('invoices.html',rows=rows,q=q,status=status)
@app.route('/invoices/add',methods=['GET','POST'])
@app.route('/invoices/<int:invoice_id>/edit',methods=['GET','POST'])
@login_required
def invoice_edit(invoice_id=None):
    db=get_db();row=owner_record('invoices',invoice_id) if invoice_id else None;items=db.execute('SELECT * FROM invoice_items WHERE invoice_id=? ORDER BY id',(invoice_id,)).fetchall() if row else [];prefs=db.execute('SELECT gst_enabled,gst_percent FROM user_settings WHERE user_id=?',(g.user['id'],)).fetchone();default_gst=(prefs['gst_percent'] if prefs and prefs['gst_enabled'] else 0)
    if request.method=='POST':
        try:
            customer=request.form.get('customer_name','').strip();contact=request.form.get('contact_number','').strip();dt=request.form.get('invoice_date','');status=request.form.get('payment_status','Unpaid');method=request.form.get('payment_method','').strip();discount=request.form.get('discount','0');gst=request.form.get('gst_percent','0');paid=money(request.form.get('amount_paid','0'));lines=invoice_form_data(request.form)
            if not customer or len(customer)>100:raise ValueError('Customer name is required (maximum 100 characters).')
            if len(contact)>30 or len(method)>50:raise ValueError('Contact number or payment method is too long.')
            if not parse_date(dt):raise ValueError('Enter a valid invoice date.')
            if status not in ('Paid','Unpaid','Partially Paid'):raise ValueError('Choose a valid payment status.')
            subtotal,disc,tax,total=invoice_totals(lines,discount,gst)
            if paid<0 or paid>total:raise ValueError('Amount paid must be between zero and the invoice total.')
            if status=='Paid' and paid!=total:paid=total
            if status=='Unpaid':paid=Decimal('0.00')
            if status=='Partially Paid' and (paid<=0 or paid>=total):raise ValueError('Partially paid invoices must have an amount paid greater than zero and less than the total.')
            actual_status='Paid' if paid==total else ('Unpaid' if paid==0 else 'Partially Paid')
            values=(customer,contact or None,dt,float(subtotal),float(disc),float(gst),float(tax),float(total),actual_status,method or None,None,float(paid))
            if row:
                db.execute('UPDATE invoices SET customer_name=?,contact_number=?,invoice_date=?,subtotal=?,discount=?,gst_percent=?,gst_amount=?,grand_total=?,payment_status=?,payment_method=?,notes=?,amount_paid=?,updated_at=datetime(\'now\') WHERE id=? AND user_id=?',values+(invoice_id,g.user['id']));db.execute('DELETE FROM invoice_items WHERE invoice_id=?',(invoice_id,));inv_id=invoice_id
            else:
                n=db.execute('SELECT MAX(CAST(SUBSTR(invoice_number,5) AS INTEGER)) FROM invoices WHERE user_id=?',(g.user['id'],)).fetchone()[0] or 0;number=f'INV-{n+1:04d}'
                cur=db.execute('INSERT INTO invoices(user_id,invoice_number,customer_name,contact_number,invoice_date,subtotal,discount,gst_percent,gst_amount,grand_total,payment_status,payment_method,amount_paid) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(g.user['id'],number)+values[:10]+(values[11],));inv_id=cur.lastrowid
            for desc,qty,price in lines:db.execute('INSERT INTO invoice_items(invoice_id,description,quantity,unit_price,line_total) VALUES(?,?,?,?,?)',(inv_id,desc,float(qty),float(price),float((qty*price).quantize(Decimal('0.01')))))
            db.commit();flash('Invoice saved.','success');return redirect(url_for('invoice_detail',invoice_id=inv_id))
        except (ValueError,InvalidOperation,sqlite3.Error) as e:db.rollback();flash(str(e) or 'Unable to save invoice.','error')
        row=request.form;items=[{'description':d,'quantity':q,'unit_price':p} for d,q,p in zip(request.form.getlist('description[]'),request.form.getlist('quantity[]'),request.form.getlist('unit_price[]'))]
    return render_template('invoice_form.html',row=row,items=items,today=date.today().isoformat(),editing=bool(invoice_id),default_gst=default_gst)
@app.route('/invoices/<int:invoice_id>')
@login_required
def invoice_detail(invoice_id):
    row=owner_record('invoices',invoice_id);items=get_db().execute('SELECT * FROM invoice_items WHERE invoice_id=?',(invoice_id,)).fetchall();return render_template('invoice_detail.html',invoice=row,items=items)
@app.route('/invoices/<int:invoice_id>/delete',methods=['POST'])
@login_required
def invoice_delete(invoice_id):
    owner_record('invoices',invoice_id);db=get_db();db.execute('DELETE FROM invoices WHERE id=? AND user_id=?',(invoice_id,g.user['id']));db.commit();flash('Invoice deleted.','success');return redirect(url_for('invoices'))
@app.route('/invoices/<int:invoice_id>/pdf')
@login_required
def invoice_pdf(invoice_id):
    inv=owner_record('invoices',invoice_id);items=get_db().execute('SELECT * FROM invoice_items WHERE invoice_id=?',(invoice_id,)).fetchall()
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except ImportError:
        flash('PDF support is not installed. Run pip install -r requirements.txt.', 'error')
        return redirect(url_for('invoice_detail', invoice_id=invoice_id))
    from xml.sax.saxutils import escape
    font_candidates = [os.environ.get('GOATCARE_PDF_FONT'),
        r'C:\Windows\Fonts\arial.ttf', r'C:\Windows\Fonts\Nirmala.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        '/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf']
    font_name = 'Helvetica'
    for font_path in font_candidates:
        if font_path and os.path.isfile(font_path):
            try:
                pdfmetrics.registerFont(TTFont('GoatCareUnicode', font_path))
                font_name = 'GoatCareUnicode'
                break
            except Exception:
                continue
    currency = '₹' if font_name == 'GoatCareUnicode' else 'INR '
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=18*mm, leftMargin=18*mm,
                            topMargin=16*mm, bottomMargin=16*mm)
    styles = getSampleStyleSheet()
    styles['Title'].fontName = font_name
    styles['Normal'].fontName = font_name
    styles['Italic'].fontName = font_name
    styles.add(ParagraphStyle(name='GoatCareSmall', parent=styles['Normal'], fontName=font_name, fontSize=9))
    styles.add(ParagraphStyle(name='GoatCareHeader', parent=styles['Normal'], fontName=font_name, fontSize=9, textColor=colors.white))
    story = [Paragraph('GoatCare', styles['Title']),
             Paragraph('Goat Farm Management', styles['Normal']), Spacer(1, 8*mm),
             Paragraph(f"<b>Invoice:</b> {escape(inv['invoice_number'])} &nbsp;&nbsp; <b>Date:</b> {escape(inv['invoice_date'])}", styles['Normal']),
             Paragraph(f"<b>Bill To:</b> {escape(inv['customer_name'])} &nbsp;&nbsp; <b>Contact:</b> {escape(inv['contact_number'] or '—')}", styles['Normal']),
             Spacer(1, 8*mm)]
    data = [[Paragraph('<b>Description</b>', styles['GoatCareHeader']), Paragraph('<b>Quantity</b>', styles['GoatCareHeader']), Paragraph('<b>Unit Price</b>', styles['GoatCareHeader']), Paragraph('<b>Amount</b>', styles['GoatCareHeader'])]]
    for item in items:
        data.append([Paragraph(escape(item['description']), styles['GoatCareSmall']),
                     f"{item['quantity']:g}", f"{currency}{item['unit_price']:,.2f}",
                     f"{currency}{item['line_total']:,.2f}"])
    table = Table(data, colWidths=[85*mm, 25*mm, 35*mm, 35*mm], repeatRows=1)
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#174d38')),
        ('TEXTCOLOR',(0,0),(-1,0),colors.white),('GRID',(0,0),(-1,-1),.4,colors.HexColor('#d9e2dc')),
        ('ALIGN',(1,1),(-1,-1),'RIGHT'),('FONTNAME',(0,0),(-1,-1),font_name),('PADDING',(0,0),(-1,-1),7)]))
    story += [table, Spacer(1, 8*mm)]
    summary = [['Subtotal',f"{currency}{inv['subtotal']:,.2f}"],
        ['Discount',f"{currency}{inv['discount']:,.2f}"],
        [f"GST ({inv['gst_percent']:g}%)",f"{currency}{inv['gst_amount']:,.2f}"],
        ['Grand Total',f"{currency}{inv['grand_total']:,.2f}"],
        ['Amount Paid',f"{currency}{inv['amount_paid']:,.2f}"],
        ['Balance',f"{currency}{inv['grand_total']-inv['amount_paid']:,.2f}"],
        ['Payment Status',inv['payment_status']]]
    summary_table = Table(summary, colWidths=[65*mm,45*mm], hAlign='RIGHT')
    summary_table.setStyle(TableStyle([('GRID',(0,0),(-1,-1),.3,colors.lightgrey),
        ('ALIGN',(1,0),(1,-1),'RIGHT'),('FONTNAME',(0,0),(-1,-1),font_name),
        ('FONTNAME',(0,3),(-1,3),font_name),('BACKGROUND',(0,3),(-1,3),colors.HexColor('#e8f1eb')),
        ('PADDING',(0,0),(-1,-1),6)]))
    story += [summary_table, Spacer(1, 10*mm), Paragraph('Thank you for your business.', styles['Italic'])]
    doc.build(story)
    response = make_response(buf.getvalue())
    response.headers['Content-Type'] = 'application/pdf'
    response.headers['Content-Disposition'] = f"attachment; filename={inv['invoice_number']}.pdf"
    return response

# Dashboard, reports, settings.
@app.route('/dashboard')
@login_required
def dashboard():
    db=get_db();uid=g.user['id'];stats={}
    stats['total_goats']=db.execute('SELECT COUNT(*) FROM goats WHERE user_id=?',(uid,)).fetchone()[0]
    stats['male_goats']=db.execute("SELECT COUNT(*) FROM goats WHERE user_id=? AND gender='Male'",(uid,)).fetchone()[0]
    stats['female_goats']=db.execute("SELECT COUNT(*) FROM goats WHERE user_id=? AND gender='Female'",(uid,)).fetchone()[0]
    stats['young_goats']=db.execute("SELECT COUNT(*) FROM goats WHERE user_id=? AND date_of_birth>=?",(uid,(date.today()-timedelta(days=365)).isoformat())).fetchone()[0]
    for kind,table in [('deworming','deworming_records'),('vaccination','vaccination_records')]:
        stats[kind+'_due']=db.execute(f'SELECT COUNT(*) FROM {table} WHERE user_id=? AND completed=0 AND next_due_date<=?',(uid,(date.today()+timedelta(days=30)).isoformat())).fetchone()[0]
        stats[kind+'_overdue']=db.execute(f'SELECT COUNT(*) FROM {table} WHERE user_id=? AND completed=0 AND next_due_date<?',(uid,date.today().isoformat())).fetchone()[0]
    stats['overdue_treatments']=stats['deworming_overdue']+stats['vaccination_overdue'];stats['total_invoices']=db.execute('SELECT COUNT(*) FROM invoices WHERE user_id=?',(uid,)).fetchone()[0];stats['total_expenses']=db.execute('SELECT COALESCE(SUM(purchase_price),0) FROM goats WHERE user_id=?',(uid,)).fetchone()[0]
    months=[];dw=[];vx=[]
    for offset in range(5,-1,-1):
        first=month_start(offset); nxt=month_start(offset-1) if offset else month_start(-1);months.append(first.strftime('%b %y'))
        dw.append(db.execute('SELECT COUNT(*) FROM deworming_records WHERE user_id=? AND treatment_date>=? AND treatment_date<?',(uid,first.isoformat(),nxt.isoformat())).fetchone()[0]);vx.append(db.execute('SELECT COUNT(*) FROM vaccination_records WHERE user_id=? AND vaccination_date>=? AND vaccination_date<?',(uid,first.isoformat(),nxt.isoformat())).fetchone()[0])
    recent=db.execute("SELECT 'Deworming' kind,medicine_name item,treatment_date dt FROM deworming_records WHERE user_id=? UNION ALL SELECT 'Vaccination',vaccine_name,vaccination_date FROM vaccination_records WHERE user_id=? UNION ALL SELECT 'Goat added',name,substr(created_at,1,10) FROM goats WHERE user_id=? UNION ALL SELECT 'Invoice',invoice_number,invoice_date FROM invoices WHERE user_id=? ORDER BY dt DESC LIMIT 6",(uid,uid,uid,uid)).fetchall()
    refresh_notifications(uid);upcoming=db.execute('SELECT message,level FROM notifications WHERE user_id=? ORDER BY is_read,created_at DESC LIMIT 5',(uid,)).fetchall()
    return render_template('dashboard.html',stats=stats,months=months,dw=dw,vx=vx,recent=recent,upcoming=upcoming)

@app.route('/reports')
@login_required
def reports():
    db=get_db();uid=g.user['id'];herd=db.execute("SELECT breed,COUNT(*) n FROM goats WHERE user_id=? GROUP BY breed ORDER BY n DESC",(uid,)).fetchall();monthly=[]
    for i in range(11,-1,-1):
        first=month_start(i);nxt=month_start(i-1) if i else month_start(-1)
        dw=db.execute('SELECT COUNT(*) FROM deworming_records WHERE user_id=? AND treatment_date>=? AND treatment_date<?',(uid,first.isoformat(),nxt.isoformat())).fetchone()[0];vx=db.execute('SELECT COUNT(*) FROM vaccination_records WHERE user_id=? AND vaccination_date>=? AND vaccination_date<?',(uid,first.isoformat(),nxt.isoformat())).fetchone()[0];monthly.append({'month':first.strftime('%b %y'),'deworming':dw,'vaccination':vx})
    billing=db.execute("SELECT payment_status,COUNT(*) count,COALESCE(SUM(grand_total),0) total FROM invoices WHERE user_id=? GROUP BY payment_status",(uid,)).fetchall();history=db.execute('SELECT r.treatment_date dt,r.medicine_name item,g.name goat,\'Deworming\' kind FROM deworming_records r JOIN goats g ON g.id=r.goat_id WHERE r.user_id=? UNION ALL SELECT r.vaccination_date,r.vaccine_name,g.name,\'Vaccination\' FROM vaccination_records r JOIN goats g ON g.id=r.goat_id WHERE r.user_id=? ORDER BY dt DESC LIMIT 100',(uid,uid)).fetchall()
    return render_template('reports.html',herd=herd,monthly=monthly,billing=billing,history=history)

@app.route('/settings',methods=['GET','POST'])
@login_required
def settings():
    db=get_db();row=db.execute('SELECT * FROM user_settings WHERE user_id=?',(g.user['id'],)).fetchone()
    if request.method=='POST':
        full=request.form.get('full_name','').strip();farm=request.form.get('farm_name','').strip();contact=request.form.get('contact_number','').strip();address=request.form.get('address','').strip();gst=request.form.get('gst_percent','0');enabled=1 if request.form.get('gst_enabled')=='on' else 0
        errors=[]
        if not full or len(full)>80:errors.append('Enter a valid owner name.')
        if len(farm)>80 or len(contact)>30 or len(address)>300:errors.append('One or more settings fields are too long.')
        try:rate=float(gst);assert math.isfinite(rate) and 0<=rate<=100
        except Exception:rate=0;errors.append('GST must be between 0 and 100%.')
        if not errors:
            db.execute('UPDATE users SET full_name=?,farm_name=? WHERE id=?',(full,farm or None,g.user['id']));db.execute('''INSERT INTO user_settings(user_id,farm_name,owner_name,contact_number,email,address,gst_enabled,gst_percent) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET farm_name=excluded.farm_name,owner_name=excluded.owner_name,contact_number=excluded.contact_number,email=excluded.email,address=excluded.address,gst_enabled=excluded.gst_enabled,gst_percent=excluded.gst_percent''',(g.user['id'],farm or None,full,contact or None,g.user['email'],address or None,enabled,rate));db.commit();flash('Settings saved.','success');return redirect(url_for('settings'))
        for e in errors:flash(e,'error')
        row=request.form
    return render_template('settings.html',settings=row)

@app.errorhandler(400)
def bad_request(e):return render_template('error.html',code=400,message='Your form session expired. Refresh the page and try again.'),400
@app.errorhandler(404)
def not_found(e):return render_template('error.html',code=404,message='Page not found.'),404
@app.errorhandler(500)
def server_error(e):return render_template('error.html',code=500,message='Something went wrong. Please try again.'),500
if __name__=='__main__':app.run(debug=os.environ.get('FLASK_DEBUG')=='1')
