from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify
from flask_mysqldb import MySQL
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import MySQLdb.cursors
import re
import secrets
from datetime import datetime, timedelta
import uuid
import os
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config.from_object('config.Config')

# Add these additional configurations
app.config['MYSQL_HOST'] = 'localhost'
app.config['MYSQL_USER'] = 'root'
app.config['MYSQL_PASSWORD'] = ''
app.config['MYSQL_DB'] = 'insurance_db'
app.config['MYSQL_CURSORCLASS'] = 'DictCursor'
app.config['SECRET_KEY'] = 'your-secret-key-change-this-in-production'
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=1)

# Upload configuration (must be after app creation)
UPLOAD_FOLDER = 'static/uploads/users'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 2 * 1024 * 1024  # 2MB max

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

mysql = MySQL(app)

# ... rest of your code ...

# Add context processor for templates
@app.context_processor
def utility_processor():
    def now():
        return datetime.now()
    return dict(now=now)

# Decorators
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'logged_in' not in session:
            flash('Please login first', 'danger')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'admin_id' not in session:
            flash('Admin access required', 'danger')
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return decorated_function

# ==================== PUBLIC ROUTES ====================
# ==================== PUBLIC ROUTES ====================

# Home page (fetches active policies from database)
@app.route('/')
def index():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('''
            SELECT p.*, pc.name as category_name, pc.icon 
            FROM policies p 
            JOIN policy_categories pc ON p.category_id = pc.id 
            WHERE p.status = 'active'
            ORDER BY pc.name, p.policy_name
        ''')
        policies = cursor.fetchall()
        for policy in policies:
            if not policy.get('icon'):
                category_icons = {
                    'Life Insurance': 'fa-heart',
                    'Health Insurance': 'fa-hospital',
                    'Motor Insurance': 'fa-car',
                    'Travel Insurance': 'fa-plane',
                    'Home Insurance': 'fa-home'
                }
                policy['icon'] = category_icons.get(policy['category_name'], 'fa-shield-alt')
        return render_template('index.html', policies=policies)
    except Exception as e:
        print(f"Error loading policies: {e}")
        return render_template('index.html', policies=[])
    finally:
        if cursor:
            cursor.close()


# Contact form submission
@app.route('/contact', methods=['POST'])
def contact():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip()
        message = request.form.get('message', '').strip()

        if not all([name, email, message]):
            flash('Please fill in all fields', 'danger')
            return redirect(url_for('index'))

        # Get user_id if logged in
        user_id = None
        if 'logged_in' in session and session.get('logged_in'):
            user_id = session.get('user_id')

        # Ensure table exists (already handled, but keep for safety)
        cursor.execute("SHOW TABLES LIKE 'contact_messages'")
        if not cursor.fetchone():
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS contact_messages (
                    id INT PRIMARY KEY AUTO_INCREMENT,
                    name VARCHAR(100) NOT NULL,
                    email VARCHAR(100) NOT NULL,
                    message TEXT NOT NULL,
                    user_id INT DEFAULT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    is_read BOOLEAN DEFAULT FALSE,
                    status ENUM('new', 'read', 'replied') DEFAULT 'new',
                    reply TEXT DEFAULT NULL
                )
            ''')

        # Insert with user_id
        cursor.execute('''
            INSERT INTO contact_messages (name, email, message, user_id) 
            VALUES (%s, %s, %s, %s)
        ''', (name, email, message, user_id))

        mysql.connection.commit()
        flash('Thank you for contacting us! We will get back to you soon.', 'success')

    except Exception as e:
        print(f"Contact form error: {str(e)}")
        flash(f'Error sending message: {str(e)}', 'danger')
    finally:
        if cursor:
            cursor.close()

    return redirect(url_for('index'))
# ==================== USER AUTHENTICATION ====================
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        cursor = None
        try:
            cursor = mysql.connection.cursor()

            # Get form data
            username = request.form.get('username', '').strip()
            email = request.form.get('email', '').strip()
            password = request.form.get('password', '')
            full_name = request.form.get('full_name', '').strip()
            phone = request.form.get('phone', '').strip()
            address = request.form.get('address', '').strip()
            dob = request.form.get('dob', '')
            occupation = request.form.get('occupation', '').strip()
            income = request.form.get('income', 0)

            # Validate required fields
            if not all([username, email, password, full_name, phone, address, dob]):
                flash('All fields marked with * are required', 'danger')
                return redirect(url_for('register'))

            # --- AGE VALIDATION (must be 16 or older) ---
            try:
                born = datetime.strptime(dob, '%Y-%m-%d').date()
                today = datetime.now().date()
                age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
                if age < 16:
                    flash('You must be at least 16 years old to register.', 'danger')
                    return redirect(url_for('register'))
            except ValueError:
                flash('Invalid date of birth format.', 'danger')
                return redirect(url_for('register'))

            # Check if user exists
            cursor.execute('SELECT * FROM users WHERE username = %s OR email = %s', (username, email))
            account = cursor.fetchone()
            if account:
                flash('Username or Email already exists!', 'danger')
                return redirect(url_for('register'))

            # --- Profile Picture Upload ---
            profile_pic = None
            if 'profile_pic' in request.files:
                file = request.files['profile_pic']
                if file and file.filename != '' and allowed_file(file.filename):
                    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
                    ext = file.filename.rsplit('.', 1)[1].lower()
                    unique_name = f"{secrets.randbelow(1000000)}_{username}_{ext}"
                    filename = secure_filename(unique_name)
                    file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                    file.save(file_path)
                    profile_pic = filename

            # Hash password
            hashed_password = generate_password_hash(password)

            # Insert user
            cursor.execute('''
                INSERT INTO users 
                (username, email, password, full_name, phone, address, date_of_birth, 
                 occupation, annual_income, is_active, profile_pic) 
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ''', (username, email, hashed_password, full_name, phone, address, dob,
                  occupation, income, True, profile_pic))

            mysql.connection.commit()
            flash('Registration successful! Please login.', 'success')
            return redirect(url_for('login'))

        except Exception as e:
            mysql.connection.rollback()
            flash(f'Registration failed: {str(e)}', 'danger')
            return redirect(url_for('register'))
        finally:
            if cursor:
                cursor.close()

    return render_template('register.html')

# User Login
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        cursor = None
        try:
            cursor = mysql.connection.cursor()
            username = request.form.get('username', '').strip()
            password = request.form.get('password', '')
            
            if not username or not password:
                flash('Please enter username and password', 'danger')
                return redirect(url_for('login'))
            
            cursor.execute('SELECT * FROM users WHERE username = %s', (username,))
            user = cursor.fetchone()
            
            if user and check_password_hash(user['password'], password):
                # Check if user is active/blocked
                if not user.get('is_active', True):
                    flash('Your account has been blocked. Please contact admin.', 'danger')
                    return redirect(url_for('login'))
                
                session.permanent = True
                session['logged_in'] = True
                session['user_id'] = user['id']
                session['username'] = user['username']
                session['user_name'] = user['full_name']
                session['role'] = 'user'
                
                flash(f'Welcome back, {user["full_name"]}!', 'success')
                return redirect(url_for('user_dashboard'))
            else:
                flash('Invalid username or password', 'danger')
        except Exception as e:
            flash(f'Login error: {str(e)}', 'danger')
        finally:
            if cursor:
                cursor.close()
    
    return render_template('login.html')

# Admin Login
@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        cursor = None
        try:
            cursor = mysql.connection.cursor()
            username = request.form.get('username', '').strip()
            password = request.form.get('password', '')
            
            print(f"Login attempt - Username: {username}")  # Debug
            
            cursor.execute('SELECT * FROM admins WHERE username = %s', (username,))
            admin = cursor.fetchone()
            
            if admin and check_password_hash(admin['password'], password):
                session.permanent = True
                session['admin_id'] = admin['id']
                session['admin_name'] = admin['full_name']
                session['role'] = 'admin'
                
                flash(f'Welcome Admin, {admin["full_name"]}!', 'success')
                return redirect(url_for('admin_dashboard'))
            else:
                flash('Invalid admin credentials', 'danger')
                
        except Exception as e:
            print(f"Error: {str(e)}")  # Debug
            flash(f'Admin login error: {str(e)}', 'danger')
        finally:
            if cursor:
                cursor.close()
    
    return render_template('admin/login.html')

# ==================== USER ROUTES ====================

# User Dashboard
@app.route('/user/dashboard')
@login_required
def user_dashboard():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        # Get user statistics
        cursor.execute('SELECT COUNT(*) as total FROM user_policies WHERE user_id = %s', (session['user_id'],))
        result = cursor.fetchone()
        total_policies = result['total'] if result else 0
        
        cursor.execute('SELECT COUNT(*) as pending FROM user_policies WHERE user_id = %s AND status = "pending"', (session['user_id'],))
        result = cursor.fetchone()
        pending_policies = result['pending'] if result else 0
        
        cursor.execute('SELECT COUNT(*) as approved FROM user_policies WHERE user_id = %s AND status = "approved"', (session['user_id'],))
        result = cursor.fetchone()
        approved_policies = result['approved'] if result else 0
        
        # Get user's average feedback rating (ratings they've given in feedback)
        cursor.execute('SELECT AVG(rating) as avg_feedback_rating FROM feedback WHERE user_id = %s', (session['user_id'],))
        result = cursor.fetchone()
        avg_feedback_rating = round(result['avg_feedback_rating'], 1) if result and result['avg_feedback_rating'] else 0
        
        # Get average rating of policies the user has rated
        cursor.execute('''
            SELECT AVG(rating) as avg_policy_rating 
            FROM policy_ratings 
            WHERE user_id = %s
        ''', (session['user_id'],))
        result = cursor.fetchone()
        avg_policy_rating = round(result['avg_policy_rating'], 1) if result and result['avg_policy_rating'] else 0
        
        # Get count of feedback submitted
        cursor.execute('SELECT COUNT(*) as feedback_count FROM feedback WHERE user_id = %s', (session['user_id'],))
        feedback_count = cursor.fetchone()['feedback_count']
        
        # Get count of policies rated
        cursor.execute('SELECT COUNT(*) as rated_policies_count FROM policy_ratings WHERE user_id = %s', (session['user_id'],))
        rated_policies_count = cursor.fetchone()['rated_policies_count']
        
        # Get recent policies
        cursor.execute('''
            SELECT up.*, p.policy_name, pc.name as category_name 
            FROM user_policies up 
            JOIN policies p ON up.policy_id = p.id 
            JOIN policy_categories pc ON p.category_id = pc.id 
            WHERE up.user_id = %s 
            ORDER BY up.application_date DESC LIMIT 5
        ''', (session['user_id'],))
        recent_policies = cursor.fetchall()
        
        return render_template('user/dashboard.html', 
                             total_policies=total_policies,
                             pending_policies=pending_policies,
                             approved_policies=approved_policies,
                             avg_feedback_rating=avg_feedback_rating,
                             avg_policy_rating=avg_policy_rating,
                             feedback_count=feedback_count,
                             rated_policies_count=rated_policies_count,
                             recent_policies=recent_policies)
    
    except Exception as e:
        print(f"Error in user_dashboard: {str(e)}")  # Debug print
        flash(f'Error loading dashboard: {str(e)}', 'danger')
        return render_template('user/dashboard.html', 
                             total_policies=0, 
                             pending_policies=0, 
                             approved_policies=0, 
                             avg_feedback_rating=0,
                             avg_policy_rating=0, 
                             feedback_count=0,
                             rated_policies_count=0, 
                             recent_policies=[])
    finally:
        if cursor:
            cursor.close()

# User Profile
# User Profile (updated)
@app.route('/user/profile')
@login_required
def user_profile():
    cursor = None
    try:
        cursor = mysql.connection.cursor()

        # Get user details
        cursor.execute('SELECT * FROM users WHERE id = %s', (session['user_id'],))
        user = cursor.fetchone()

        if not user:
            flash('User not found', 'danger')
            return redirect(url_for('user_dashboard'))

        # Get statistics
        cursor.execute('SELECT COUNT(*) as total FROM user_policies WHERE user_id = %s', (session['user_id'],))
        total_policies = cursor.fetchone()['total']

        cursor.execute('SELECT COUNT(*) as approved FROM user_policies WHERE user_id = %s AND status = "approved"',
                       (session['user_id'],))
        approved_policies = cursor.fetchone()['approved']

        cursor.execute('SELECT COUNT(*) as pending FROM user_policies WHERE user_id = %s AND status = "pending"',
                       (session['user_id'],))
        pending_policies = cursor.fetchone()['pending']

        # Get recent activities (applications)
        cursor.execute('''
            SELECT up.*, p.policy_name 
            FROM user_policies up 
            JOIN policies p ON up.policy_id = p.id 
            WHERE up.user_id = %s 
            ORDER BY up.application_date DESC LIMIT 5
        ''', (session['user_id'],))
        recent_activities = cursor.fetchall()

        # ========== NEW: Get last 3 payments ==========
        # In user_profile route, replace the payment query with:
        cursor.execute('''
            SELECT p.*, pol.policy_name
            FROM payments p
            JOIN user_policies up ON p.user_policy_id = up.id
            JOIN policies pol ON up.policy_id = pol.id
            WHERE p.user_id = %s AND p.status = 'success'
            ORDER BY p.payment_date DESC
        ''', (session['user_id'],))
        recent_payments = cursor.fetchall()
        # Convert Decimal amounts to float
        for payment in recent_payments:
            payment['amount'] = float(payment['amount']) if payment['amount'] else 0.0
            payment['interest_applied'] = float(payment['interest_applied']) if payment['interest_applied'] else 0.0

        return render_template('user/profile.html',
                               user=user,
                               total_policies=total_policies,
                               approved_policies=approved_policies,
                               pending_policies=pending_policies,
                               recent_activities=recent_activities,
                               recent_payments=recent_payments)  # <-- added

    except Exception as e:
        print(f"ERROR in user_profile: {str(e)}")
        flash(f'Error loading profile: {str(e)}', 'danger')
        return redirect(url_for('user_dashboard'))
    finally:
        if cursor:
            cursor.close()
# Edit Profile
# Edit Profile
@app.route('/user/edit-profile', methods=['GET', 'POST'])
@login_required
def edit_profile():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        if request.method == 'POST':
            phone = request.form.get('phone', '').strip()
            address = request.form.get('address', '').strip()
            occupation = request.form.get('occupation', '').strip()
            
            # Handle profile picture upload
            profile_pic = None
            if 'profile_pic' in request.files:
                file = request.files['profile_pic']
                if file and file.filename != '' and allowed_file(file.filename):
                    # Ensure upload folder exists
                    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
                    
                    # Get current user's profile pic to delete old one
                    cursor.execute('SELECT profile_pic FROM users WHERE id = %s', (session['user_id'],))
                    old_pic = cursor.fetchone()
                    if old_pic and old_pic['profile_pic']:
                        old_path = os.path.join(app.config['UPLOAD_FOLDER'], old_pic['profile_pic'])
                        if os.path.exists(old_path):
                            os.remove(old_path)
                    
                    # Create unique filename
                    ext = file.filename.rsplit('.', 1)[1].lower()
                    unique_name = f"{secrets.randbelow(1000000)}_{session['username']}_{ext}"
                    filename = secure_filename(unique_name)
                    file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                    file.save(file_path)
                    profile_pic = filename
            
            # Update query (with or without profile_pic)
            if profile_pic:
                cursor.execute('''
                    UPDATE users 
                    SET phone = %s, address = %s, occupation = %s, profile_pic = %s, updated_at = NOW()
                    WHERE id = %s
                ''', (phone, address, occupation, profile_pic, session['user_id']))
            else:
                cursor.execute('''
                    UPDATE users 
                    SET phone = %s, address = %s, occupation = %s, updated_at = NOW()
                    WHERE id = %s
                ''', (phone, address, occupation, session['user_id']))
            
            mysql.connection.commit()
            flash('Profile updated successfully!', 'success')
            return redirect(url_for('user_profile'))
        
        # GET request - show edit form
        cursor.execute('SELECT * FROM users WHERE id = %s', (session['user_id'],))
        user = cursor.fetchone()
        
        return render_template('user/edit_profile.html', user=user)
    
    except Exception as e:
        mysql.connection.rollback()
        flash(f'Error updating profile: {str(e)}', 'danger')
        return redirect(url_for('user_profile'))
    finally:
        if cursor:
            cursor.close()
# View all policies
@app.route('/user/policies')
@login_required
def user_policies():
    cursor = None
    try:
        cursor = mysql.connection.cursor()

        # Get all active policies with category info
        cursor.execute('''
            SELECT p.*, pc.name as category_name, pc.icon 
            FROM policies p 
            JOIN policy_categories pc ON p.category_id = pc.id 
            WHERE p.status = 'active'
            ORDER BY pc.name, p.policy_name
        ''')
        policies = cursor.fetchall()

        # Set default icons for any policies with missing icons
        for policy in policies:
            if not policy.get('icon'):
                category_icons = {
                    'Life Insurance': 'fa-heart',
                    'Health Insurance': 'fa-hospital',
                    'Motor Insurance': 'fa-car',
                    'Travel Insurance': 'fa-plane',
                    'Home Insurance': 'fa-home'
                }
                policy['icon'] = category_icons.get(policy['category_name'], 'fa-shield-alt')

        return render_template('user/policies.html', policies=policies)

    except Exception as e:
        flash(f'Error loading policies: {str(e)}', 'danger')
        return render_template('user/policies.html', policies=[])
    finally:
        if cursor:
            cursor.close()

# Apply for policy
@app.route('/user/apply/<int:policy_id>', methods=['GET', 'POST'])
@login_required
def apply_policy(policy_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()

        # GET – show the application form
        if request.method == 'GET':
            cursor.execute('''
                SELECT p.*, pc.name as category_name 
                FROM policies p 
                JOIN policy_categories pc ON p.category_id = pc.id 
                WHERE p.id = %s
            ''', (policy_id,))
            policy = cursor.fetchone()

            if not policy:
                flash('Policy not found', 'danger')
                return redirect(url_for('user_policies'))

            return render_template('user/apply_policy.html', policy=policy)

        # POST – process the application
        nominee_name = request.form.get('nominee_name', '').strip()
        nominee_relation = request.form.get('nominee_relation', '').strip()
        payment_method = request.form.get('payment_method', '').strip()
        payment_frequency = request.form.get('payment_frequency', 'monthly').strip()

        if not all([nominee_name, nominee_relation, payment_method]):
            flash('Please fill in all required fields', 'danger')
            return redirect(url_for('apply_policy', policy_id=policy_id))

        # Get policy details
        cursor.execute('SELECT * FROM policies WHERE id = %s', (policy_id,))
        policy = cursor.fetchone()
        if not policy:
            flash('Policy not found', 'danger')
            return redirect(url_for('user_policies'))

        # Calculate per-period premium amount
        monthly_premium = float(policy['premium_amount'])
        if payment_frequency == 'monthly':
            premium_amount_period = monthly_premium
        else:  # yearly
            premium_amount_period = monthly_premium * 12

        # Policy dates
        start_date = datetime.now().date()
        end_date = start_date + timedelta(days=policy['policy_term'] * 365)
        next_payment_due = start_date   # first payment due immediately

        # Insert into user_policies (include all payment fields)
        cursor.execute('''
            INSERT INTO user_policies 
            (user_id, policy_id, nominee_name, nominee_relation, payment_method, 
             policy_start_date, policy_end_date, status,
             payment_frequency, premium_amount_period, next_payment_due)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'pending', %s, %s, %s)
        ''', (session['user_id'], policy_id, nominee_name, nominee_relation,
              payment_method, start_date, end_date,
              payment_frequency, premium_amount_period, next_payment_due))

        mysql.connection.commit()
        user_policy_id = cursor.lastrowid

        flash('Application submitted! Please complete your first payment.', 'info')
        return redirect(url_for('make_payment', user_policy_id=user_policy_id))

    except Exception as e:
        mysql.connection.rollback()
        flash(f'Error applying for policy: {str(e)}', 'danger')
        return redirect(url_for('user_policies'))
    finally:
        if cursor:
            cursor.close()

@app.route('/user/payment/<int:user_policy_id>')
@login_required
def make_payment(user_policy_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('''
            SELECT up.*, p.policy_name, p.policy_number, p.premium_amount as base_premium
            FROM user_policies up
            JOIN policies p ON up.policy_id = p.id
            WHERE up.id = %s AND up.user_id = %s
        ''', (user_policy_id, session['user_id']))
        policy_record = cursor.fetchone()

        if not policy_record:
            flash('Policy not found', 'danger')
            return redirect(url_for('my_applications'))

        # Convert Decimal fields to float
        for field in ['premium_amount_period', 'base_premium']:
            if policy_record.get(field) is not None:
                policy_record[field] = float(policy_record[field])
            else:
                policy_record[field] = 0.0

        # Recalculate if premium_amount_period is 0 (fallback)
        if policy_record['premium_amount_period'] == 0:
            base = policy_record['base_premium']
            freq = policy_record['payment_frequency']
            if freq == 'monthly':
                policy_record['premium_amount_period'] = base
            else:
                policy_record['premium_amount_period'] = base * 12

        premium_amount = policy_record['premium_amount_period']
        due_date = policy_record['next_payment_due']
        today = datetime.now().date()

        # Handle NULL due_date (first payment)
        if due_date is None:
            due_date = today

        # Determine if payment is required and if interest applies
        show_payment_required = (today >= due_date)
        interest_applied = False
        interest_amount = 0.0
        amount_due = premium_amount

        if show_payment_required and today > due_date:
            interest_amount = premium_amount * 0.03
            amount_due = premium_amount + interest_amount
            interest_applied = True

        return render_template('user/payment.html',
                               policy=policy_record,
                               premium_amount=premium_amount,
                               amount_due=round(amount_due, 2),
                               interest_amount=round(interest_amount, 2),
                               due_date=due_date,
                               interest_applied=interest_applied,
                               show_payment_required=show_payment_required)
    except Exception as e:
        import traceback
        traceback.print_exc()
        flash(f'Error loading payment page: {str(e)}', 'danger')
        return redirect(url_for('my_applications'))
    finally:
        if cursor:
            cursor.close()

@app.route('/user/payment/process/<int:user_policy_id>', methods=['POST'])
@login_required
def process_payment(user_policy_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('''
            SELECT up.*, p.premium_amount as base_premium
            FROM user_policies up
            JOIN policies p ON up.policy_id = p.id
            WHERE up.id = %s AND up.user_id = %s
        ''', (user_policy_id, session['user_id']))
        policy_record = cursor.fetchone()

        if not policy_record:
            flash('Invalid policy', 'danger')
            return redirect(url_for('my_applications'))

        # Convert Decimal to float
        for field in ['premium_amount_period', 'base_premium']:
            if policy_record.get(field) is not None:
                policy_record[field] = float(policy_record[field])
            else:
                policy_record[field] = 0.0

        # Recalculate if needed
        if policy_record['premium_amount_period'] == 0:
            base = policy_record['base_premium']
            freq = policy_record['payment_frequency']
            if freq == 'monthly':
                premium_amount = base
            else:
                premium_amount = base * 12
        else:
            premium_amount = policy_record['premium_amount_period']

        today = datetime.now().date()
        due_date = policy_record['next_payment_due']

        # Interest applies if today > due_date (regardless of last_payment_date)
        interest = 0.0
        paid_amount = premium_amount
        if due_date is not None and today > due_date:
            interest = premium_amount * 0.03
            paid_amount = premium_amount + interest

        # Generate unique transaction ID
        transaction_id = f"TXN{datetime.now().strftime('%Y%m%d%H%M%S')}{uuid.uuid4().hex[:6].upper()}"

        # Insert payment record with interest_applied
        cursor.execute('''
            INSERT INTO payments (user_policy_id, user_id, amount, payment_date, 
                                  payment_method, transaction_id, interest_applied, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'success')
        ''', (user_policy_id, session['user_id'], paid_amount, today,
              policy_record['payment_method'], transaction_id, interest))

        # Update user_policies with new due date
        last_payment_date = today
        frequency = policy_record['payment_frequency']
        if frequency == 'monthly':
            next_due = last_payment_date + timedelta(days=30)
        else:
            next_due = last_payment_date + timedelta(days=365)

        cursor.execute('''
            UPDATE user_policies
            SET last_payment_date = %s,
                next_payment_due = %s,
                premium_amount_period = %s
            WHERE id = %s
        ''', (last_payment_date, next_due, premium_amount, user_policy_id))

        mysql.connection.commit()
        flash(f'Payment of ₹{paid_amount:.2f} successful! Transaction ID: {transaction_id}. Next payment due on {next_due}.', 'success')
        return redirect(url_for('my_applications'))
    except Exception as e:
        mysql.connection.rollback()
        import traceback
        traceback.print_exc()
        flash(f'Payment failed: {str(e)}', 'danger')
        return redirect(url_for('make_payment', user_policy_id=user_policy_id))
    finally:
        if cursor:
            cursor.close()


@app.route('/user/payment-history')
@login_required
def user_payment_history():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('''
            SELECT p.*, pol.policy_name, pol.policy_number
            FROM payments p
            JOIN user_policies up ON p.user_policy_id = up.id
            JOIN policies pol ON up.policy_id = pol.id
            WHERE p.user_id = %s AND p.status = 'success'
            ORDER BY p.payment_date DESC
        ''', (session['user_id'],))
        payments = cursor.fetchall()
        # Convert Decimal to float
        for payment in payments:
            payment['amount'] = float(payment['amount']) if payment['amount'] else 0.0
            payment['interest_applied'] = float(payment['interest_applied']) if payment['interest_applied'] else 0.0
            payment['base_amount'] = payment['amount'] - payment['interest_applied']

        # Get summary statistics
        total_payments = len(payments)
        total_amount = sum(p['amount'] for p in payments)
        total_interest = sum(p['interest_applied'] for p in payments)

        return render_template('user/payment_history.html',
                               payments=payments,
                               total_payments=total_payments,
                               total_amount=total_amount,
                               total_interest=total_interest)
    except Exception as e:
        flash(f'Error loading payment history: {str(e)}', 'danger')
        return redirect(url_for('user_profile'))
    finally:
        if cursor:
            cursor.close()

# My applications
@app.route('/user/applications')
@login_required
def my_applications():
    cursor = None
    try:
        cursor = mysql.connection.cursor()

        # --- Policy Applications ---
        cursor.execute('''
            SELECT up.*, p.policy_name, p.policy_number, pc.name as category_name,
                   p.coverage_amount, p.premium_amount,
                   c.id as claim_id, c.status as claim_status
            FROM user_policies up 
            JOIN policies p ON up.policy_id = p.id 
            JOIN policy_categories pc ON p.category_id = pc.id 
            LEFT JOIN claims c ON up.id = c.user_policy_id
            WHERE up.user_id = %s 
            ORDER BY up.application_date DESC
        ''', (session['user_id'],))
        applications = cursor.fetchall()

        # --- Claim Requests ---
        cursor.execute('''
            SELECT c.*, p.policy_name
            FROM claims c
            JOIN user_policies up ON c.user_policy_id = up.id
            JOIN policies p ON up.policy_id = p.id
            WHERE up.user_id = %s
            ORDER BY c.claim_date DESC
        ''', (session['user_id'],))
        claims = cursor.fetchall()

        return render_template('user/my_applications.html',
                               applications=applications,
                               claims=claims,
                               policy_count=len(applications),
                               claim_count=len(claims))

    except Exception as e:
        flash(f'Error loading applications: {str(e)}', 'danger')
        return render_template('user/my_applications.html',
                               applications=[],
                               claims=[],
                               policy_count=0,
                               claim_count=0)
    finally:
        if cursor:
            cursor.close()

@app.route('/user/application/details/<int:application_id>')
@login_required
def user_application_details(application_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        cursor.execute('''
            SELECT up.*, 
                   p.policy_name, p.policy_number, p.coverage_amount, p.premium_amount,
                   p.policy_term, pc.name as category_name,
                   c.id as claim_id, c.claim_number, c.claim_amount as claim_amount_requested,
                   c.claim_type, c.incident_date, c.incident_description, c.status as claim_status,
                   c.approved_amount, c.approved_date as claim_approved_date, 
                   c.comments as claim_comments,
                   c.account_holder, c.bank_name, c.account_number, c.ifsc_code
            FROM user_policies up 
            JOIN policies p ON up.policy_id = p.id
            JOIN policy_categories pc ON p.category_id = pc.id
            LEFT JOIN claims c ON up.id = c.user_policy_id
            WHERE up.id = %s AND up.user_id = %s
        ''', (application_id, session['user_id']))
        
        application = cursor.fetchone()
        
        if not application:
            return jsonify({'success': False, 'message': 'Application not found'})
        
        # Format dates for JSON
        application['application_date'] = application['application_date'].strftime('%Y-%m-%d %H:%M') if application['application_date'] else None
        application['approved_date'] = application['approved_date'].strftime('%Y-%m-%d') if application['approved_date'] else None
        application['policy_start_date'] = application['policy_start_date'].strftime('%Y-%m-%d') if application['policy_start_date'] else None
        application['policy_end_date'] = application['policy_end_date'].strftime('%Y-%m-%d') if application['policy_end_date'] else None
        
        if application.get('incident_date'):
            application['incident_date'] = application['incident_date'].strftime('%Y-%m-%d')
        if application.get('claim_approved_date'):
            application['claim_approved_date'] = application['claim_approved_date'].strftime('%Y-%m-%d')
        
        # Format numbers
        application['premium_amount'] = float(application['premium_amount']) if application['premium_amount'] else 0
        application['coverage_amount'] = float(application['coverage_amount']) if application['coverage_amount'] else 0
        application['claim_amount_requested'] = float(application['claim_amount_requested']) if application['claim_amount_requested'] else 0
        application['approved_amount'] = float(application['approved_amount']) if application['approved_amount'] else 0
        
        return jsonify({'success': True, 'application': application})
        
    except Exception as e:
        print(f"Error in user_application_details: {str(e)}")
        return jsonify({'success': False, 'message': str(e)})
    finally:
        if cursor:
            cursor.close()


# Apply for claim
@app.route('/user/claim/<int:user_policy_id>', methods=['GET', 'POST'])
@login_required
def apply_claim(user_policy_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        if request.method == 'POST':
            claim_amount = request.form.get('claim_amount', 0)
            claim_type = request.form.get('claim_type', '')
            incident_date = request.form.get('incident_date', '')
            incident_description = request.form.get('incident_description', '').strip()
            
            # Bank details
            account_holder = request.form.get('account_holder', '').strip()
            bank_name = request.form.get('bank_name', '').strip()
            account_number = request.form.get('account_number', '').strip()
            ifsc_code = request.form.get('ifsc_code', '').strip()
            
            if not all([claim_amount, claim_type, incident_date, incident_description, 
                        account_holder, bank_name, account_number, ifsc_code]):
                flash('Please fill in all required fields', 'danger')
                return redirect(url_for('apply_claim', user_policy_id=user_policy_id))
            
            # Generate unique claim number
            claim_number = f"CLM{datetime.now().strftime('%Y%m%d')}{secrets.randbelow(10000):04d}"
            
            cursor.execute('''
                INSERT INTO claims 
                (user_policy_id, claim_number, claim_amount, claim_type, incident_date, 
                 incident_description, account_holder, bank_name, account_number, ifsc_code, status) 
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending')
            ''', (user_policy_id, claim_number, claim_amount, claim_type, incident_date, 
                  incident_description, account_holder, bank_name, account_number, ifsc_code))
            
            mysql.connection.commit()
            flash('Claim submitted successfully!', 'success')
            return redirect(url_for('my_applications'))
        
        # Get policy details
        cursor.execute('''
            SELECT up.*, p.policy_name, p.coverage_amount 
            FROM user_policies up 
            JOIN policies p ON up.policy_id = p.id 
            WHERE up.id = %s AND up.user_id = %s
        ''', (user_policy_id, session['user_id']))
        policy = cursor.fetchone()
        
        if not policy:
            flash('Invalid policy', 'danger')
            return redirect(url_for('my_applications'))
        
        return render_template('user/claim.html', policy=policy)
    
    except Exception as e:
        mysql.connection.rollback()
        flash(f'Error submitting claim: {str(e)}', 'danger')
        return redirect(url_for('my_applications'))
    finally:
        if cursor:
            cursor.close()


@app.route('/user/claim/details/<int:claim_id>')
@login_required
def user_claim_details(claim_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('''
            SELECT c.*, p.policy_name
            FROM claims c
            JOIN user_policies up ON c.user_policy_id = up.id
            JOIN policies p ON up.policy_id = p.id
            WHERE c.id = %s AND up.user_id = %s
        ''', (claim_id, session['user_id']))
        claim = cursor.fetchone()
        if not claim:
            return jsonify({'success': False, 'message': 'Claim not found'})
        
        # Format dates
        if claim.get('incident_date'):
            claim['incident_date'] = claim['incident_date'].strftime('%Y-%m-%d')
        if claim.get('claim_date'):
            claim['claim_date'] = claim['claim_date'].strftime('%Y-%m-%d')
        if claim.get('approved_date'):
            claim['approved_date'] = claim['approved_date'].strftime('%Y-%m-%d')
        
        return jsonify({'success': True, 'claim': claim})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})
    finally:
        if cursor:
            cursor.close()          

# Submit feedback
@app.route('/user/feedback', methods=['GET', 'POST'])
@login_required
def submit_feedback():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        # Check if feedback table exists, create if not
        cursor.execute("SHOW TABLES LIKE 'feedback'")
        if not cursor.fetchone():
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS feedback (
                    id INT PRIMARY KEY AUTO_INCREMENT,
                    user_id INT,
                    rating INT CHECK (rating >= 1 AND rating <= 5),
                    comments TEXT,
                    feedback_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                )
            ''')
            mysql.connection.commit()
        
        if request.method == 'POST':
            rating = request.form.get('rating', 0)
            comments = request.form.get('comments', '').strip()
            
            # Better validation for rating
            try:
                rating = int(rating)
                if rating < 1 or rating > 5:
                    flash('Please select a valid rating between 1 and 5', 'danger')
                    return redirect(url_for('submit_feedback'))
            except ValueError:
                flash('Invalid rating value', 'danger')
                return redirect(url_for('submit_feedback'))
            
            cursor.execute('''
                INSERT INTO feedback (user_id, rating, comments) 
                VALUES (%s, %s, %s)
            ''', (session['user_id'], rating, comments))
            
            mysql.connection.commit()
            flash('Thank you for your valuable feedback!', 'success')
            return redirect(url_for('user_dashboard'))
    
    except Exception as e:
        mysql.connection.rollback()
        flash(f'Error submitting feedback: {str(e)}', 'danger')
    finally:
        if cursor:
            cursor.close()
    
    return render_template('user/feedback.html')

# Rate a policy
@app.route('/user/rate_policy/<int:policy_id>', methods=['POST'])
@login_required
def rate_policy(policy_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        rating = request.form.get('rating', 0)
        review = request.form.get('review', '').strip()
        
        if not rating:
            return jsonify({'success': False, 'message': 'Rating is required'})
        
        cursor.execute('''
            INSERT INTO policy_ratings (user_id, policy_id, rating, review) 
            VALUES (%s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE rating = VALUES(rating), review = VALUES(review)
        ''', (session['user_id'], policy_id, rating, review))
        
        mysql.connection.commit()
        
        return jsonify({'success': True, 'message': 'Rating submitted successfully'})
        
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})
    finally:
        if cursor:
            cursor.close()

# Ask question to admin
@app.route('/user/ask_question', methods=['GET', 'POST'])
@login_required
def ask_question():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        if request.method == 'POST':
            question = request.form.get('question', '').strip()
            
            if not question:
                flash('Please enter your question', 'danger')
                return redirect(url_for('ask_question'))
            
            cursor.execute('''
                INSERT INTO questions (user_id, question) 
                VALUES (%s, %s)
            ''', (session['user_id'], question))
            
            mysql.connection.commit()
            flash('Your question has been submitted. Admin will respond soon.', 'success')
            return redirect(url_for('user_dashboard'))
        
        # Get previous questions and answers
        cursor.execute('SELECT * FROM questions WHERE user_id = %s ORDER BY asked_date DESC', (session['user_id'],))
        questions = cursor.fetchall()
        
        return render_template('user/ask_question.html', questions=questions)
    
    except Exception as e:
        flash(f'Error: {str(e)}', 'danger')
        return render_template('user/ask_question.html', questions=[])
    finally:
        if cursor:
            cursor.close()


@app.route('/user/messages')
@login_required
def user_messages():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        user_id = session['user_id']

        # Get user's email as well
        cursor.execute('SELECT email FROM users WHERE id = %s', (user_id,))
        user = cursor.fetchone()
        user_email = user['email'] if user else None

        # Fetch messages where user_id matches OR email matches (for old messages)
        cursor.execute('''
            SELECT * FROM contact_messages 
            WHERE user_id = %s OR (user_id IS NULL AND email = %s)
            ORDER BY created_at DESC
        ''', (user_id, user_email))
        messages = cursor.fetchall()

        return render_template('user/messages.html', messages=messages)
    except Exception as e:
        flash(f'Error loading messages: {str(e)}', 'danger')
        return render_template('user/messages.html', messages=[])
    finally:
        if cursor:
            cursor.close()
# ==================== ADMIN ROUTES ====================
# ==================== ADMIN ROUTES ====================

# Admin Dashboard
@app.route('/admin/dashboard')
@admin_required
def admin_dashboard():
    cursor = None
    # Initialize all variables with default values
    total_users = 0
    total_policies = 0
    total_applications = 0
    pending_applications = 0
    approved_applications = 0
    total_claims = 0
    pending_claims = 0
    total_messages = 0
    total_questions = 0
    total_feedback = 0
    avg_feedback_rating = 0
    recent_applications = []
    total_payments_count = 0  # <-- ADDED
    total_payments_amount = 0.0  # <-- ADDED

    try:
        cursor = mysql.connection.cursor()

        # Get users count
        cursor.execute('SELECT COUNT(*) as total FROM users')
        result = cursor.fetchone()
        total_users = result['total'] if result else 0

        # Get policies count
        cursor.execute('SELECT COUNT(*) as total FROM policies')
        result = cursor.fetchone()
        total_policies = result['total'] if result else 0

        # Get total applications
        cursor.execute('SELECT COUNT(*) as total FROM user_policies')
        result = cursor.fetchone()
        total_applications = result['total'] if result else 0

        # Get pending applications
        cursor.execute('SELECT COUNT(*) as pending FROM user_policies WHERE status = "pending"')
        result = cursor.fetchone()
        pending_applications = result['pending'] if result else 0

        # Get approved applications
        cursor.execute('SELECT COUNT(*) as approved FROM user_policies WHERE status = "approved"')
        result = cursor.fetchone()
        approved_applications = result['approved'] if result else 0

        # Get total claims and pending claims
        try:
            cursor.execute("SHOW TABLES LIKE 'claims'")
            if cursor.fetchone():
                cursor.execute('SELECT COUNT(*) as total FROM claims')
                result = cursor.fetchone()
                total_claims = result['total'] if result and result['total'] is not None else 0

                cursor.execute('SELECT COUNT(*) as pending FROM claims WHERE status = "pending"')
                result = cursor.fetchone()
                pending_claims = result['pending'] if result and result['pending'] is not None else 0

                print(f"Total claims found: {total_claims}, Pending claims: {pending_claims}")
            else:
                print("Claims table does not exist")
                total_claims = 0
                pending_claims = 0
        except Exception as e:
            print(f"Error fetching claims count: {str(e)}")
            total_claims = 0
            pending_claims = 0

        # Get contact messages count
        try:
            cursor.execute("SHOW TABLES LIKE 'contact_messages'")
            if cursor.fetchone():
                cursor.execute('SELECT COUNT(*) as total FROM contact_messages')
                result = cursor.fetchone()
                total_messages = result['total'] if result else 0
        except:
            total_messages = 0

        # Get pending questions count
        try:
            cursor.execute("SHOW TABLES LIKE 'questions'")
            if cursor.fetchone():
                cursor.execute('SELECT COUNT(*) as total FROM questions WHERE status = "pending"')
                result = cursor.fetchone()
                total_questions = result['total'] if result else 0
        except:
            total_questions = 0

        # Get feedback statistics
        try:
            cursor.execute("SHOW TABLES LIKE 'feedback'")
            if cursor.fetchone():
                cursor.execute('SELECT COUNT(*) as total FROM feedback')
                result = cursor.fetchone()
                total_feedback = result['total'] if result else 0

                cursor.execute('SELECT AVG(rating) as avg FROM feedback')
                result = cursor.fetchone()
                avg_feedback_rating = round(result['avg'], 1) if result and result['avg'] else 0
        except:
            total_feedback = 0
            avg_feedback_rating = 0

        # ADDED: Get payments statistics (count and total amount)
        try:
            cursor.execute("SHOW TABLES LIKE 'payments'")
            if cursor.fetchone():
                cursor.execute('SELECT COUNT(*) as count, SUM(amount) as total FROM payments WHERE status = "success"')
                result = cursor.fetchone()
                total_payments_count = result['count'] if result and result['count'] else 0
                total_payments_amount = float(result['total']) if result and result['total'] else 0.0
                print(f"Payments: {total_payments_count} successful payments totaling ₹{total_payments_amount}")
            else:
                print("Payments table does not exist yet")
                total_payments_count = 0
                total_payments_amount = 0.0
        except Exception as e:
            print(f"Error fetching payments stats: {str(e)}")
            total_payments_count = 0
            total_payments_amount = 0.0

        # Get recent applications
        try:
            cursor.execute('''
                SELECT up.*, u.full_name, p.policy_name 
                FROM user_policies up 
                JOIN users u ON up.user_id = u.id 
                JOIN policies p ON up.policy_id = p.id 
                ORDER BY up.application_date DESC LIMIT 5
            ''')
            recent_applications = cursor.fetchall()
        except Exception as e:
            print(f"Error fetching recent applications: {str(e)}")
            recent_applications = []

        # Print final values for debugging
        print(f"Dashboard Stats - Users: {total_users}, Policies: {total_policies}")
        print(
            f"Applications - Total: {total_applications}, Pending: {pending_applications}, Approved: {approved_applications}")
        print(
            f"Total Claims: {total_claims}, Pending Claims: {pending_claims}, Messages: {total_messages}, Questions: {total_questions}, Feedback: {total_feedback}")
        print(f"Payments: Count={total_payments_count}, Total Amount={total_payments_amount}")

    except Exception as e:
        print(f"Error in admin_dashboard: {str(e)}")
        flash(f'Error loading dashboard: {str(e)}', 'danger')

    finally:
        if cursor:
            cursor.close()

    return render_template('admin/dashboard.html',
                           total_users=total_users,
                           total_policies=total_policies,
                           total_applications=total_applications,
                           pending_applications=pending_applications,
                           approved_applications=approved_applications,
                           total_claims=total_claims,
                           pending_claims=pending_claims,
                           total_messages=total_messages,
                           total_questions=total_questions,
                           total_feedback=total_feedback,
                           avg_feedback_rating=avg_feedback_rating,
                           recent_applications=recent_applications,
                           total_payments_count=total_payments_count,  # <-- ADDED
                           total_payments_amount=total_payments_amount)  # <-- ADDED

# Manage Users
@app.route('/admin/users')
@admin_required
def admin_users():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('SELECT * FROM users ORDER BY created_at DESC')
        users = cursor.fetchall()
        return render_template('admin/users.html', users=users)
    except Exception as e:
        flash(f'Error loading users: {str(e)}', 'danger')
        return render_template('admin/users.html', users=[])
    finally:
        if cursor:
            cursor.close()


@app.route('/admin/user/update/<int:user_id>', methods=['GET', 'POST'])
@admin_required
def update_user(user_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()

        if request.method == 'POST':
            # Only update the status (is_active)
            is_active = request.form.get('is_active') == 'on'  # 'on' for active, 'off' for blocked

            cursor.execute('''
                UPDATE users 
                SET is_active = %s 
                WHERE id = %s
            ''', (is_active, user_id))

            mysql.connection.commit()
            flash(f'User status updated to {"ACTIVE" if is_active else "BLOCKED"}!', 'success')
            return redirect(url_for('admin_users'))

        # GET request - fetch user details
        cursor.execute('SELECT * FROM users WHERE id = %s', (user_id,))
        user = cursor.fetchone()

        if not user:
            flash('User not found', 'danger')
            return redirect(url_for('admin_users'))

        return render_template('admin/update_user.html', user=user)

    except Exception as e:
        mysql.connection.rollback()
        flash(f'Error updating user status: {str(e)}', 'danger')
        return redirect(url_for('admin_users'))
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/user/view/<int:user_id>')
@admin_required
def view_user(user_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        # Get user details
        cursor.execute('SELECT * FROM users WHERE id = %s', (user_id,))
        user = cursor.fetchone()
        
        if not user:
            flash('User not found', 'danger')
            return redirect(url_for('admin_users'))
        
        # Get user statistics
        cursor.execute('SELECT COUNT(*) as total FROM user_policies WHERE user_id = %s', (user_id,))
        total_policies = cursor.fetchone()['total']
        
        cursor.execute('SELECT COUNT(*) as approved FROM user_policies WHERE user_id = %s AND status = "approved"', (user_id,))
        approved_policies = cursor.fetchone()['approved']
        
        cursor.execute('SELECT COUNT(*) as pending FROM user_policies WHERE user_id = %s AND status = "pending"', (user_id,))
        pending_policies = cursor.fetchone()['pending']
        
        # Get average rating from policy ratings
        cursor.execute('SELECT AVG(rating) as avg_rating FROM policy_ratings WHERE user_id = %s', (user_id,))
        result = cursor.fetchone()
        avg_rating = round(result['avg_rating'], 1) if result and result['avg_rating'] else 0
        
        user_stats = {
            'total_policies': total_policies,
            'approved_policies': approved_policies,
            'pending_policies': pending_policies,
            'avg_rating': avg_rating
        }
        
        # Get recent policies
        cursor.execute('''
            SELECT up.*, p.policy_name, p.premium_amount
            FROM user_policies up
            JOIN policies p ON up.policy_id = p.id
            WHERE up.user_id = %s
            ORDER BY up.application_date DESC
            LIMIT 5
        ''', (user_id,))
        recent_policies = cursor.fetchall()
        
        return render_template('admin/view_user.html', 
                             user=user, 
                             user_stats=user_stats, 
                             recent_policies=recent_policies)
    
    except Exception as e:
        flash(f'Error loading user details: {str(e)}', 'danger')
        return redirect(url_for('admin_users'))
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/user/delete/<int:user_id>')
@admin_required
def delete_user(user_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('DELETE FROM users WHERE id = %s', (user_id,))
        mysql.connection.commit()
        flash('User deleted successfully', 'success')
    except Exception as e:
        flash(f'Error deleting user: {str(e)}', 'danger')
    finally:
        if cursor:
            cursor.close()
    
    return redirect(url_for('admin_users'))

# Manage Policy Categories
@app.route('/admin/categories')
@admin_required
def admin_categories():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('SELECT * FROM policy_categories ORDER BY name')
        categories = cursor.fetchall()
        return render_template('admin/categories.html', categories=categories)
    except Exception as e:
        flash(f'Error loading categories: {str(e)}', 'danger')
        return render_template('admin/categories.html', categories=[])
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/category/add', methods=['GET', 'POST'])
@admin_required
def add_category():
    if request.method == 'POST':
        cursor = None
        try:
            cursor = mysql.connection.cursor()
            name = request.form.get('name', '').strip()
            description = request.form.get('description', '').strip()
            icon = request.form.get('icon', 'fa-shield-alt').strip()

            if not name:
                flash('Category name is required', 'danger')
                return redirect(url_for('add_category'))

            cursor.execute('''
                INSERT INTO policy_categories (name, description, icon) 
                VALUES (%s, %s, %s)
            ''', (name, description, icon))

            mysql.connection.commit()
            flash('Category added successfully', 'success')
            return redirect(url_for('admin_categories'))

        except Exception as e:
            mysql.connection.rollback()
            flash(f'Error adding category: {str(e)}', 'danger')
        finally:
            if cursor:
                cursor.close()

    return render_template('admin/add_category.html')

@app.route('/admin/category/view/<int:category_id>')
@admin_required
def view_category(category_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()

        # Get category details
        cursor.execute('SELECT * FROM policy_categories WHERE id = %s', (category_id,))
        category = cursor.fetchone()

        if not category:
            flash('Category not found', 'danger')
            return redirect(url_for('admin_categories'))

        # Get policies in this category
        cursor.execute('''
            SELECT * FROM policies 
            WHERE category_id = %s 
            ORDER BY policy_name
        ''', (category_id,))
        policies = cursor.fetchall()

        # Get statistics
        cursor.execute('SELECT COUNT(*) as total FROM policies WHERE category_id = %s', (category_id,))
        total_policies = cursor.fetchone()['total']

        cursor.execute('SELECT AVG(premium_amount) as avg_premium FROM policies WHERE category_id = %s', (category_id,))
        result = cursor.fetchone()
        avg_premium = round(result['avg_premium'], 2) if result and result['avg_premium'] else 0

        cursor.execute('SELECT AVG(coverage_amount) as avg_coverage FROM policies WHERE category_id = %s', (category_id,))
        result = cursor.fetchone()
        avg_coverage = round(result['avg_coverage'], 2) if result and result['avg_coverage'] else 0

        stats = {
            'total_policies': total_policies,
            'avg_premium': avg_premium,
            'avg_coverage': avg_coverage
        }

        return render_template('admin/view_category.html',
                             category=category,
                             policies=policies,
                             stats=stats)

    except Exception as e:
        flash(f'Error loading category details: {str(e)}', 'danger')
        return redirect(url_for('admin_categories'))
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/category/update/<int:category_id>', methods=['GET', 'POST'])
@admin_required
def update_category(category_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()

        if request.method == 'POST':
            name = request.form.get('name', '').strip()
            description = request.form.get('description', '').strip()
            icon = request.form.get('icon', 'fa-shield-alt').strip()

            if not name:
                flash('Category name is required', 'danger')
                return redirect(url_for('update_category', category_id=category_id))

            cursor.execute('''
                UPDATE policy_categories 
                SET name = %s, description = %s, icon = %s 
                WHERE id = %s
            ''', (name, description, icon, category_id))

            mysql.connection.commit()
            flash('Category updated successfully', 'success')
            return redirect(url_for('admin_categories'))

        cursor.execute('SELECT * FROM policy_categories WHERE id = %s', (category_id,))
        category = cursor.fetchone()

        if not category:
            flash('Category not found', 'danger')
            return redirect(url_for('admin_categories'))

        return render_template('admin/update_category.html', category=category)

    except Exception as e:
        flash(f'Error updating category: {str(e)}', 'danger')
        return redirect(url_for('admin_categories'))
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/category/delete/<int:category_id>')
@admin_required
def delete_category(category_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('DELETE FROM policy_categories WHERE id = %s', (category_id,))
        mysql.connection.commit()
        flash('Category deleted successfully', 'success')
    except Exception as e:
        flash(f'Error deleting category: {str(e)}', 'danger')
    finally:
        if cursor:
            cursor.close()

    return redirect(url_for('admin_categories'))

# Manage Policies
@app.route('/admin/policies')
@admin_required
def admin_policies():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('''
            SELECT p.*, pc.name as category_name 
            FROM policies p 
            JOIN policy_categories pc ON p.category_id = pc.id 
            ORDER BY pc.name, p.policy_name
        ''')
        policies = cursor.fetchall()
        return render_template('admin/policies.html', policies=policies)
    except Exception as e:
        flash(f'Error loading policies: {str(e)}', 'danger')
        return render_template('admin/policies.html', policies=[])
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/policy/add', methods=['GET', 'POST'])
@admin_required
def add_policy():
    cursor = None
    try:
        cursor = mysql.connection.cursor()

        if request.method == 'POST':
            category_id = request.form.get('category_id')
            policy_name = request.form.get('policy_name', '').strip()
            description = request.form.get('description', '').strip()
            coverage_amount = request.form.get('coverage_amount', 0)
            premium_amount = request.form.get('premium_amount', 0)
            policy_term = request.form.get('policy_term', 1)
            min_age = request.form.get('min_age', 18)
            max_age = request.form.get('max_age', 65)
            features = request.form.get('features', '').strip()
            status = request.form.get('status', 'active')

            if not all([category_id, policy_name, coverage_amount, premium_amount]):
                flash('Please fill in all required fields', 'danger')
                return redirect(url_for('add_policy'))

            # Generate unique policy number
            policy_number = f"POL{datetime.now().strftime('%Y%m%d')}{secrets.randbelow(10000):04d}"

            cursor.execute('''
                INSERT INTO policies 
                (category_id, policy_name, policy_number, description, coverage_amount, 
                 premium_amount, policy_term, min_age, max_age, features, status) 
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ''', (category_id, policy_name, policy_number, description, coverage_amount,
                  premium_amount, policy_term, min_age, max_age, features, status))

            mysql.connection.commit()
            flash('Policy added successfully', 'success')
            return redirect(url_for('admin_policies'))

        cursor.execute('SELECT * FROM policy_categories ORDER BY name')
        categories = cursor.fetchall()

        return render_template('admin/add_policy.html', categories=categories)

    except Exception as e:
        flash(f'Error adding policy: {str(e)}', 'danger')
        return redirect(url_for('admin_policies'))
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/policy/view/<int:policy_id>')
@admin_required
def view_policy(policy_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()

        # Get policy details with category info
        cursor.execute('''
            SELECT p.*, pc.name as category_name, pc.icon as category_icon,
                   pc.description as category_description
            FROM policies p 
            JOIN policy_categories pc ON p.category_id = pc.id 
            WHERE p.id = %s
        ''', (policy_id,))

        policy = cursor.fetchone()

        if not policy:
            flash('Policy not found', 'danger')
            return redirect(url_for('admin_policies'))

        # Get application statistics for this policy
        cursor.execute('SELECT COUNT(*) as total_applications FROM user_policies WHERE policy_id = %s', (policy_id,))
        total_applications = cursor.fetchone()['total_applications']

        cursor.execute('SELECT COUNT(*) as approved_applications FROM user_policies WHERE policy_id = %s AND status = "approved"', (policy_id,))
        approved_applications = cursor.fetchone()['approved_applications']

        cursor.execute('SELECT AVG(rating) as avg_rating FROM policy_ratings WHERE policy_id = %s', (policy_id,))
        result = cursor.fetchone()
        avg_rating = round(result['avg_rating'], 1) if result and result['avg_rating'] else 0

        # Get recent applications for this policy
        cursor.execute('''
            SELECT up.*, u.full_name, u.email 
            FROM user_policies up
            JOIN users u ON up.user_id = u.id
            WHERE up.policy_id = %s
            ORDER BY up.application_date DESC
            LIMIT 5
        ''', (policy_id,))
        recent_applications = cursor.fetchall()

        stats = {
            'total_applications': total_applications,
            'approved_applications': approved_applications,
            'avg_rating': avg_rating
        }

        return render_template('admin/view_policy.html',
                             policy=policy,
                             stats=stats,
                             recent_applications=recent_applications)

    except Exception as e:
        flash(f'Error loading policy details: {str(e)}', 'danger')
        return redirect(url_for('admin_policies'))
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/policy/update/<int:policy_id>', methods=['GET', 'POST'])
@admin_required
def update_policy(policy_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()

        if request.method == 'POST':
            category_id = request.form.get('category_id')
            policy_name = request.form.get('policy_name', '').strip()
            description = request.form.get('description', '').strip()
            coverage_amount = request.form.get('coverage_amount', 0)
            premium_amount = request.form.get('premium_amount', 0)
            policy_term = request.form.get('policy_term', 1)
            min_age = request.form.get('min_age', 18)
            max_age = request.form.get('max_age', 65)
            features = request.form.get('features', '').strip()
            status = request.form.get('status', 'active')

            cursor.execute('''
                UPDATE policies 
                SET category_id = %s, policy_name = %s, description = %s, 
                    coverage_amount = %s, premium_amount = %s, policy_term = %s, 
                    min_age = %s, max_age = %s, features = %s, status = %s 
                WHERE id = %s
            ''', (category_id, policy_name, description, coverage_amount,
                  premium_amount, policy_term, min_age, max_age, features, status, policy_id))

            mysql.connection.commit()
            flash('Policy updated successfully', 'success')
            return redirect(url_for('admin_policies'))

        cursor.execute('SELECT * FROM policies WHERE id = %s', (policy_id,))
        policy = cursor.fetchone()

        if not policy:
            flash('Policy not found', 'danger')
            return redirect(url_for('admin_policies'))

        cursor.execute('SELECT * FROM policy_categories ORDER BY name')
        categories = cursor.fetchall()

        return render_template('admin/update_policy.html', policy=policy, categories=categories)

    except Exception as e:
        flash(f'Error updating policy: {str(e)}', 'danger')
        return redirect(url_for('admin_policies'))
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/policy/delete/<int:policy_id>')
@admin_required
def delete_policy(policy_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('DELETE FROM policies WHERE id = %s', (policy_id,))
        mysql.connection.commit()
        flash('Policy deleted successfully', 'success')
    except Exception as e:
        flash(f'Error deleting policy: {str(e)}', 'danger')
    finally:
        if cursor:
            cursor.close()

    return redirect(url_for('admin_policies'))

# Manage Applications
@app.route('/admin/applications')
@admin_required
def admin_applications():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('''
            SELECT up.*, u.full_name, u.email, u.phone, p.policy_name, p.policy_number,
                   p.coverage_amount, p.premium_amount,
                   c.id as claim_id, c.claim_number, c.claim_amount as claim_amount_requested,
                   c.status as claim_status
            FROM user_policies up 
            JOIN users u ON up.user_id = u.id 
            JOIN policies p ON up.policy_id = p.id 
            LEFT JOIN claims c ON up.id = c.user_policy_id
            ORDER BY up.application_date DESC
        ''')
        applications = cursor.fetchall()
        return render_template('admin/applications.html', applications=applications)
    except Exception as e:
        print(f"Error loading applications: {str(e)}")
        flash(f'Error loading applications: {str(e)}', 'danger')
        return render_template('admin/applications.html', applications=[])
    finally:
        if cursor:
            cursor.close()


@app.route('/admin/application/details/<int:application_id>')
@admin_required
def application_details(application_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        cursor.execute('''
            SELECT up.*, 
                   u.full_name, u.email, u.phone, u.address, u.date_of_birth, 
                   u.occupation, u.annual_income,
                   p.policy_name, p.policy_number, p.coverage_amount, p.premium_amount,
                   p.policy_term, p.min_age, p.max_age, p.features,
                   pc.name as category_name, pc.icon as category_icon,
                   c.id as claim_id, c.claim_number, c.claim_amount as claim_amount_requested,
                   c.incident_date, c.incident_description, c.status as claim_status,
                   c.approved_amount, c.approved_date as claim_approved_date, 
                   c.comments as claim_comments,
                   c.claim_type, c.account_holder, c.bank_name, c.account_number, 
                   c.ifsc_code, c.identity_proof, c.incident_report
            FROM user_policies up 
            JOIN users u ON up.user_id = u.id 
            JOIN policies p ON up.policy_id = p.id
            JOIN policy_categories pc ON p.category_id = pc.id
            LEFT JOIN claims c ON up.id = c.user_policy_id
            WHERE up.id = %s
        ''', (application_id,))
        
        application = cursor.fetchone()
        
        if not application:
            return jsonify({'success': False, 'message': 'Application not found'})
        
        # Format dates for JSON
        application['application_date'] = application['application_date'].strftime('%Y-%m-%d %H:%M') if application['application_date'] else None
        application['approved_date'] = application['approved_date'].strftime('%Y-%m-%d') if application['approved_date'] else None
        application['policy_start_date'] = application['policy_start_date'].strftime('%Y-%m-%d') if application['policy_start_date'] else None
        application['policy_end_date'] = application['policy_end_date'].strftime('%Y-%m-%d') if application['policy_end_date'] else None
        
        if application.get('incident_date'):
            application['incident_date'] = application['incident_date'].strftime('%Y-%m-%d')
        if application.get('claim_approved_date'):
            application['claim_approved_date'] = application['claim_approved_date'].strftime('%Y-%m-%d')
        
        application['premium_amount'] = float(application['premium_amount']) if application['premium_amount'] else 0
        application['coverage_amount'] = float(application['coverage_amount']) if application['coverage_amount'] else 0
        application['annual_income'] = float(application['annual_income']) if application['annual_income'] else 0
        application['claim_amount_requested'] = float(application['claim_amount_requested']) if application['claim_amount_requested'] else 0
        application['approved_amount'] = float(application['approved_amount']) if application['approved_amount'] else 0
        
        return jsonify({'success': True, 'application': application})
        
    except Exception as e:
        print(f"Error in application_details: {str(e)}")
        return jsonify({'success': False, 'message': str(e)})
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/application/approve/<int:application_id>', methods=['POST'])
@admin_required
def approve_application(application_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        comments = request.form.get('comments', '').strip()
        claim_amount = request.form.get('claim_amount', 0)
        approved_date = datetime.now().date()
        
        try:
            claim_amount = float(claim_amount) if claim_amount else 0
        except ValueError:
            claim_amount = 0
        
        cursor.execute('''
            SELECT up.*, u.email, u.full_name, p.policy_name, p.coverage_amount,
                   c.id as claim_id, c.claim_amount as existing_claim
            FROM user_policies up
            JOIN users u ON up.user_id = u.id
            JOIN policies p ON up.policy_id = p.id
            LEFT JOIN claims c ON up.id = c.user_policy_id
            WHERE up.id = %s
        ''', (application_id,))
        
        app_details = cursor.fetchone()
        
        if not app_details:
            flash('Application not found', 'danger')
            return redirect(url_for('admin_applications'))
        
        if claim_amount > app_details['coverage_amount']:
            flash(f'Warning: Claim amount (${claim_amount}) exceeds policy coverage (${app_details["coverage_amount"]})', 'warning')
        
        if app_details.get('claim_id'):
            cursor.execute('''
                UPDATE claims 
                SET status = 'approved', 
                    approved_amount = %s,
                    approved_date = %s,
                    comments = CONCAT(IFNULL(comments, ''), ' | Approved with application: ', %s)
                WHERE user_policy_id = %s
            ''', (claim_amount, approved_date, comments, application_id))
        
        # WITH claim_amount (after adding column to database)
        cursor.execute('''
            UPDATE user_policies 
            SET status = 'approved', 
                approved_date = %s, 
                comments = %s,
                claim_amount = %s
            WHERE id = %s
        ''', (approved_date, comments, claim_amount, application_id))
        
        mysql.connection.commit()
        flash(f'Application #{application_id} approved successfully for {app_details["full_name"]}', 'success')
        
    except Exception as e:
        mysql.connection.rollback()
        print(f"Error approving application: {str(e)}")
        flash(f'Error approving application: {str(e)}', 'danger')
    finally:
        if cursor:
            cursor.close()
    
    return redirect(url_for('admin_applications'))

@app.route('/admin/application/reject/<int:application_id>', methods=['POST'])
@admin_required
def reject_application(application_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        comments = request.form.get('comments', '').strip()
        
        if not comments:
            flash('Please provide a reason for rejection', 'danger')
            return redirect(url_for('admin_applications'))
        
        cursor.execute('''
            SELECT up.*, u.email, u.full_name, p.policy_name,
                   c.id as claim_id
            FROM user_policies up
            JOIN users u ON up.user_id = u.id
            JOIN policies p ON up.policy_id = p.id
            LEFT JOIN claims c ON up.id = c.user_policy_id
            WHERE up.id = %s
        ''', (application_id,))
        
        app_details = cursor.fetchone()
        
        if not app_details:
            flash('Application not found', 'danger')
            return redirect(url_for('admin_applications'))
        
        if app_details.get('claim_id'):
            cursor.execute('''
                UPDATE claims 
                SET status = 'rejected', 
                    comments = CONCAT(IFNULL(comments, ''), ' | Rejected: ', %s)
                WHERE user_policy_id = %s
            ''', (comments, application_id))
        
        cursor.execute('''
            UPDATE user_policies 
            SET status = 'rejected', comments = %s 
            WHERE id = %s
        ''', (comments, application_id))
        
        mysql.connection.commit()
        flash(f'Application #{application_id} rejected. Reason: {comments[:50]}...', 'success')
        
    except Exception as e:
        mysql.connection.rollback()
        print(f"Error rejecting application: {str(e)}")
        flash(f'Error rejecting application: {str(e)}', 'danger')
    finally:
        if cursor:
            cursor.close()
    
    return redirect(url_for('admin_applications'))

@app.route('/admin/applications/stats')
@admin_required
def application_stats():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        cursor.execute('SELECT COUNT(*) as total FROM user_policies')
        total = cursor.fetchone()['total']
        
        cursor.execute('SELECT COUNT(*) as pending FROM user_policies WHERE status = "pending"')
        pending = cursor.fetchone()['pending']
        
        cursor.execute('SELECT COUNT(*) as approved FROM user_policies WHERE status = "approved"')
        approved = cursor.fetchone()['approved']
        
        cursor.execute('SELECT COUNT(*) as rejected FROM user_policies WHERE status = "rejected"')
        rejected = cursor.fetchone()['rejected']
        
        cursor.execute('''
            SELECT DATE_FORMAT(application_date, '%Y-%m') as month, 
                   COUNT(*) as count 
            FROM user_policies 
            WHERE application_date >= DATE_SUB(NOW(), INTERVAL 6 MONTH)
            GROUP BY DATE_FORMAT(application_date, '%Y-%m')
            ORDER BY month DESC
        ''')
        monthly_data = cursor.fetchall()
        
        stats = {
            'total': total,
            'pending': pending,
            'approved': approved,
            'rejected': rejected,
            'monthly': monthly_data
        }
        
        return jsonify({'success': True, 'stats': stats})
        
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/applications/bulk-approve', methods=['POST'])
@admin_required
def bulk_approve_applications():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        application_ids = request.form.getlist('application_ids')
        comments = request.form.get('comments', 'Bulk approved')
        approved_date = datetime.now().date()
        
        if not application_ids:
            flash('No applications selected', 'warning')
            return redirect(url_for('admin_applications'))
        
        cursor.execute(f'''
            UPDATE user_policies 
            SET status = 'approved', 
                approved_date = %s, 
                comments = %s 
            WHERE id IN ({','.join(['%s'] * len(application_ids))})
        ''', [approved_date, comments] + list(application_ids))
        
        mysql.connection.commit()
        flash(f'{cursor.rowcount} applications approved successfully', 'success')
        
    except Exception as e:
        mysql.connection.rollback()
        flash(f'Error in bulk approval: {str(e)}', 'danger')
    finally:
        if cursor:
            cursor.close()
    
    return redirect(url_for('admin_applications'))

@app.route('/admin/applications/export')
@admin_required
def export_applications():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        cursor.execute('''
            SELECT up.id, u.full_name, u.email, u.phone, 
                   p.policy_name, p.policy_number,
                   up.application_date, up.status, up.comments,
                   up.nominee_name, up.nominee_relation,
                   up.policy_start_date, up.policy_end_date
            FROM user_policies up 
            JOIN users u ON up.user_id = u.id 
            JOIN policies p ON up.policy_id = p.id 
            ORDER BY up.application_date DESC
        ''')
        
        applications = cursor.fetchall()
        
        import csv
        from io import StringIO
        import flask
        
        si = StringIO()
        cw = csv.writer(si)
        
        cw.writerow(['ID', 'User Name', 'Email', 'Phone', 'Policy Name', 
                    'Policy Number', 'Application Date', 'Status', 'Comments',
                    'Nominee', 'Nominee Relation', 'Policy Start', 'Policy End'])
        
        for app in applications:
            cw.writerow([
                app['id'], app['full_name'], app['email'], app['phone'],
                app['policy_name'], app['policy_number'],
                app['application_date'].strftime('%Y-%m-%d') if app['application_date'] else '',
                app['status'], app['comments'] or '',
                app['nominee_name'] or '', app['nominee_relation'] or '',
                app['policy_start_date'].strftime('%Y-%m-%d') if app['policy_start_date'] else '',
                app['policy_end_date'].strftime('%Y-%m-%d') if app['policy_end_date'] else ''
            ])
        
        output = flask.make_response(si.getvalue())
        output.headers["Content-Disposition"] = "attachment; filename=applications.csv"
        output.headers["Content-type"] = "text/csv"
        
        return output
        
    except Exception as e:
        flash(f'Error exporting applications: {str(e)}', 'danger')
        return redirect(url_for('admin_applications'))
    finally:
        if cursor:
            cursor.close()


            # ==================== ADMIN CLAIM MANAGEMENT ROUTES ====================

# View all claims
# View all claims
@app.route('/admin/claims')
@admin_required
def admin_claims():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        # Get all claims with user and policy details
        cursor.execute('''
            SELECT c.*, 
                   u.full_name, u.email,
                   p.policy_name, p.policy_number
            FROM claims c
            JOIN user_policies up ON c.user_policy_id = up.id
            JOIN users u ON up.user_id = u.id
            JOIN policies p ON up.policy_id = p.id
            ORDER BY c.claim_date DESC
        ''')
        claims = cursor.fetchall()
        print(f"Total claims found: {len(claims)}")  # Debug print
        
        return render_template('admin/claims.html', claims=claims)
    except Exception as e:
        print(f"Error loading claims: {str(e)}")
        flash(f'Error loading claims: {str(e)}', 'danger')
        return render_template('admin/claims.html', claims=[])
    finally:
        if cursor:
            cursor.close()
# View single claim details
# View single claim details
@app.route('/admin/claim/<int:claim_id>')
@admin_required
def view_claim(claim_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        # FIXED: Added address and coverage_amount fields
        cursor.execute('''
            SELECT c.*, 
                   u.full_name, u.email, u.phone, u.address,
                   p.policy_name, p.policy_number, p.coverage_amount,
                   up.nominee_name, up.nominee_relation
            FROM claims c
            JOIN user_policies up ON c.user_policy_id = up.id
            JOIN users u ON up.user_id = u.id
            JOIN policies p ON up.policy_id = p.id
            WHERE c.id = %s
        ''', (claim_id,))
        claim = cursor.fetchone()
        
        if not claim:
            flash('Claim not found', 'danger')
            return redirect(url_for('admin_claims'))
        
        return render_template('admin/view_claim.html', claim=claim)
    except Exception as e:
        print(f"Error loading claim: {str(e)}")
        flash(f'Error loading claim: {str(e)}', 'danger')
        return redirect(url_for('admin_claims'))
    finally:
        if cursor:
            cursor.close()
# Approve claim
@app.route('/admin/claim/approve/<int:claim_id>', methods=['POST'])
@admin_required
def approve_claim(claim_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        approved_amount = request.form.get('approved_amount', 0)
        comments = request.form.get('comments', '').strip()
        approved_date = datetime.now().date()
        
        # Get claim details
        cursor.execute('''
            SELECT c.*, u.email, u.full_name, p.policy_name 
            FROM claims c
            JOIN user_policies up ON c.user_policy_id = up.id
            JOIN users u ON up.user_id = u.id
            JOIN policies p ON up.policy_id = p.id
            WHERE c.id = %s
        ''', (claim_id,))
        claim = cursor.fetchone()
        
        if not claim:
            flash('Claim not found', 'danger')
            return redirect(url_for('admin_claims'))
        
        # Update claim status
        cursor.execute('''
            UPDATE claims 
            SET status = 'approved', 
                approved_amount = %s,
                approved_date = %s,
                comments = %s
            WHERE id = %s
        ''', (approved_amount, approved_date, comments, claim_id))
        
        mysql.connection.commit()
        
        flash(f'Claim #{claim["claim_number"]} approved successfully for ₹{approved_amount}', 'success')
        
        # You can add email notification here
        # send_claim_approval_email(claim['email'], claim['full_name'], claim['claim_number'], approved_amount)
        
    except Exception as e:
        mysql.connection.rollback()
        print(f"Error approving claim: {str(e)}")
        flash(f'Error approving claim: {str(e)}', 'danger')
    finally:
        if cursor:
            cursor.close()
    
    return redirect(url_for('admin_claims'))

# Reject claim
@app.route('/admin/claim/reject/<int:claim_id>', methods=['POST'])
@admin_required
def reject_claim(claim_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        comments = request.form.get('comments', '').strip()
        
        if not comments:
            flash('Please provide a reason for rejection', 'danger')
            return redirect(url_for('view_claim', claim_id=claim_id))
        
        # Get claim details
        cursor.execute('''
            SELECT c.*, u.email, u.full_name 
            FROM claims c
            JOIN user_policies up ON c.user_policy_id = up.id
            JOIN users u ON up.user_id = u.id
            WHERE c.id = %s
        ''', (claim_id,))
        claim = cursor.fetchone()
        
        if not claim:
            flash('Claim not found', 'danger')
            return redirect(url_for('admin_claims'))
        
        # Update claim status
        cursor.execute('''
            UPDATE claims 
            SET status = 'rejected',
                comments = %s
            WHERE id = %s
        ''', (comments, claim_id))
        
        mysql.connection.commit()
        
        flash(f'Claim #{claim["claim_number"]} rejected. Reason: {comments[:50]}...', 'success')
        
        # You can add email notification here
        # send_claim_rejection_email(claim['email'], claim['full_name'], claim['claim_number'], comments)
        
    except Exception as e:
        mysql.connection.rollback()
        print(f"Error rejecting claim: {str(e)}")
        flash(f'Error rejecting claim: {str(e)}', 'danger')
    finally:
        if cursor:
            cursor.close()
    
    return redirect(url_for('admin_claims'))

# Get claim statistics
@app.route('/admin/claims/stats')
@admin_required
def claim_stats():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        cursor.execute('SELECT COUNT(*) as total FROM claims')
        total = cursor.fetchone()['total']
        
        cursor.execute('SELECT COUNT(*) as pending FROM claims WHERE status = "pending"')
        pending = cursor.fetchone()['pending']
        
        cursor.execute('SELECT COUNT(*) as approved FROM claims WHERE status = "approved"')
        approved = cursor.fetchone()['approved']
        
        cursor.execute('SELECT COUNT(*) as rejected FROM claims WHERE status = "rejected"')
        rejected = cursor.fetchone()['rejected']
        
        cursor.execute('SELECT SUM(approved_amount) as total_approved_amount FROM claims WHERE status = "approved"')
        result = cursor.fetchone()
        total_approved_amount = float(result['total_approved_amount']) if result and result['total_approved_amount'] else 0
        
        stats = {
            'total': total,
            'pending': pending,
            'approved': approved,
            'rejected': rejected,
            'total_approved_amount': total_approved_amount
        }
        
        return jsonify({'success': True, 'stats': stats})
        
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})
    finally:
        if cursor:
            cursor.close()

# Manage Questions
@app.route('/admin/questions')
@admin_required
def admin_questions():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('''
            SELECT q.*, u.full_name, u.email 
            FROM questions q 
            JOIN users u ON q.user_id = u.id 
            ORDER BY q.asked_date DESC
        ''')
        questions = cursor.fetchall()
        return render_template('admin/questions.html', questions=questions)
    except Exception as e:
        flash(f'Error loading questions: {str(e)}', 'danger')
        return render_template('admin/questions.html', questions=[])
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/question/answer/<int:question_id>', methods=['POST'])
@admin_required
def answer_question(question_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        answer = request.form.get('answer', '').strip()
        
        if not answer:
            flash('Please provide an answer', 'danger')
            return redirect(url_for('admin_questions'))
        
        answered_date = datetime.now()
        
        cursor.execute('''
            UPDATE questions 
            SET answer = %s, answered_date = %s, status = 'answered' 
            WHERE id = %s
        ''', (answer, answered_date, question_id))
        
        mysql.connection.commit()
        flash('Answer submitted successfully', 'success')
        
    except Exception as e:
        flash(f'Error submitting answer: {str(e)}', 'danger')
    finally:
        if cursor:
            cursor.close()
    
    return redirect(url_for('admin_questions'))

# Admin Feedback Routes
@app.route('/admin/feedback')
@admin_required
def admin_feedback():
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        cursor.execute('''
            SELECT f.*, u.username, u.full_name, u.email 
            FROM feedback f 
            JOIN users u ON f.user_id = u.id 
            ORDER BY f.feedback_date DESC
        ''')
        feedback_list = cursor.fetchall()
        
        cursor.execute('SELECT COUNT(*) as total FROM feedback')
        total = cursor.fetchone()['total']
        
        cursor.execute('SELECT AVG(rating) as avg_rating FROM feedback')
        avg_result = cursor.fetchone()
        avg_rating = round(avg_result['avg_rating'], 1) if avg_result and avg_result['avg_rating'] else 0
        
        cursor.execute('''
            SELECT rating, COUNT(*) as count 
            FROM feedback 
            GROUP BY rating 
            ORDER BY rating DESC
        ''')
        rating_distribution = cursor.fetchall()
        
        return render_template('admin/feedback.html', 
                             feedback_list=feedback_list,
                             total_feedback=total,
                             avg_rating=avg_rating,
                             rating_distribution=rating_distribution)
    
    except Exception as e:
        flash(f'Error loading feedback: {str(e)}', 'danger')
        return render_template('admin/feedback.html', 
                             feedback_list=[], 
                             total_feedback=0, 
                             avg_rating=0,
                             rating_distribution=[])
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/feedback/<int:feedback_id>')
@admin_required
def view_feedback(feedback_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        
        cursor.execute('''
            SELECT f.*, u.username, u.full_name, u.email, u.phone 
            FROM feedback f 
            JOIN users u ON f.user_id = u.id 
            WHERE f.id = %s
        ''', (feedback_id,))
        feedback = cursor.fetchone()
        
        if not feedback:
            flash('Feedback not found', 'danger')
            return redirect(url_for('admin_feedback'))
        
        return render_template('admin/view_feedback.html', feedback=feedback)
    
    except Exception as e:
        flash(f'Error loading feedback: {str(e)}', 'danger')
        return redirect(url_for('admin_feedback'))
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/feedback/delete/<int:feedback_id>')
@admin_required
def delete_feedback(feedback_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('DELETE FROM feedback WHERE id = %s', (feedback_id,))
        mysql.connection.commit()
        flash('Feedback deleted successfully', 'success')
    except Exception as e:
        flash(f'Error deleting feedback: {str(e)}', 'danger')
    finally:
        if cursor:
            cursor.close()
    
    return redirect(url_for('admin_feedback'))

# Admin Messages Routes
@app.route('/admin/messages')
@admin_required
def admin_messages():
    cursor = None
    try:
        cursor = mysql.connection.cursor()

        cursor.execute("SHOW TABLES LIKE 'contact_messages'")
        if not cursor.fetchone():
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS contact_messages (
                    id INT PRIMARY KEY AUTO_INCREMENT,
                    name VARCHAR(100) NOT NULL,
                    email VARCHAR(100) NOT NULL,
                    message TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    is_read BOOLEAN DEFAULT FALSE,
                    status ENUM('new', 'read', 'replied') DEFAULT 'new'
                )
            ''')

        cursor.execute('''
            SELECT * FROM contact_messages 
            ORDER BY created_at DESC
        ''')
        messages = cursor.fetchall()

        cursor.execute('''
            UPDATE contact_messages SET is_read = TRUE, status = 'read'
            WHERE is_read = FALSE AND status = 'new'
        ''')
        mysql.connection.commit()

        cursor.execute('SELECT COUNT(*) as unread FROM contact_messages WHERE is_read = FALSE')
        unread_count = cursor.fetchone()['unread']

        return render_template('admin/messages.html', messages=messages, unread_count=unread_count)

    except Exception as e:
        flash(f'Error loading messages: {str(e)}', 'danger')
        return render_template('admin/messages.html', messages=[], unread_count=0)
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/message/<int:message_id>')
@admin_required
def view_message(message_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()

        cursor.execute('SELECT * FROM contact_messages WHERE id = %s', (message_id,))
        message = cursor.fetchone()

        if not message:
            flash('Message not found', 'danger')
            return redirect(url_for('admin_messages'))

        return render_template('admin/view_message.html', message=message)

    except Exception as e:
        flash(f'Error loading message: {str(e)}', 'danger')
        return redirect(url_for('admin_messages'))
    finally:
        if cursor:
            cursor.close()

@app.route('/admin/message/delete/<int:message_id>')
@admin_required
def delete_message(message_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('DELETE FROM contact_messages WHERE id = %s', (message_id,))
        mysql.connection.commit()
        flash('Message deleted successfully', 'success')
    except Exception as e:
        flash(f'Error deleting message: {str(e)}', 'danger')
    finally:
        if cursor:
            cursor.close()

    return redirect(url_for('admin_messages'))


@app.route('/admin/message/reply/<int:message_id>', methods=['POST'])
@admin_required
def reply_message(message_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        reply = request.form.get('reply', '').strip()

        if not reply:
            flash('Please enter a reply', 'danger')
            return redirect(url_for('view_message', message_id=message_id))

        # Save the reply and mark as replied
        cursor.execute('''
            UPDATE contact_messages 
            SET reply = %s, status = 'replied' 
            WHERE id = %s
        ''', (reply, message_id))
        mysql.connection.commit()

        flash('Reply sent successfully', 'success')

    except Exception as e:
        flash(f'Error sending reply: {str(e)}', 'danger')
    finally:
        if cursor:
            cursor.close()

    return redirect(url_for('admin_messages'))


@app.route('/admin/payments')
@admin_required
def admin_payments():
    cursor = None
    try:
        cursor = mysql.connection.cursor()

        # Get selected month/year from query params
        year = request.args.get('year', type=int, default=datetime.now().year)
        month = request.args.get('month')
        # Convert month to int if provided and not empty
        if month is not None and month != '':
            month = int(month)
        else:
            month = None  # All months

        # Build query with optional month/year filter
        query = '''
            SELECT p.*, u.full_name, u.email, u.phone,
                   pol.policy_name, pol.policy_number,
                   up.payment_frequency
            FROM payments p
            JOIN users u ON p.user_id = u.id
            JOIN user_policies up ON p.user_policy_id = up.id
            JOIN policies pol ON up.policy_id = pol.id
            WHERE 1=1
        '''
        params = []

        if year:
            query += ' AND YEAR(p.payment_date) = %s'
            params.append(year)
        if month:
            query += ' AND MONTH(p.payment_date) = %s'
            params.append(month)

        query += ' ORDER BY p.payment_date DESC'

        cursor.execute(query, params)
        payments = cursor.fetchall()

        # Generate year range from 2020 to current year + 2
        current_year = datetime.now().year
        start_year = 2020
        # Optionally, get the minimum year from payments if earlier than 2020
        cursor.execute('SELECT MIN(YEAR(payment_date)) as min_year FROM payments')
        min_year_row = cursor.fetchone()
        if min_year_row and min_year_row['min_year'] and min_year_row['min_year'] < start_year:
            start_year = min_year_row['min_year']
        years = list(range(start_year, current_year + 3))  # include current+2

        # Calculate totals – if month is None, sum whole year
        if month:
            cursor.execute('''
                SELECT SUM(amount) as total_amount, COUNT(*) as total_payments
                FROM payments
                WHERE YEAR(payment_date) = %s AND MONTH(payment_date) = %s
            ''', (year, month))
        else:
            cursor.execute('''
                SELECT SUM(amount) as total_amount, COUNT(*) as total_payments
                FROM payments
                WHERE YEAR(payment_date) = %s
            ''', (year,))
        totals = cursor.fetchone()

        return render_template('admin/payments.html',
                               payments=payments,
                               years=years,
                               selected_year=year,
                               selected_month=month,
                               total_amount=totals['total_amount'] if totals and totals['total_amount'] else 0,
                               total_payments=totals['total_payments'] if totals and totals['total_payments'] else 0)
    except Exception as e:
        import traceback
        traceback.print_exc()
        flash(f'Error loading payments: {str(e)}', 'danger')
        return render_template('admin/payments.html', payments=[], years=[], total_amount=0, total_payments=0)
    finally:
        if cursor:
            cursor.close()


@app.route('/admin/payments/year/<int:year>')
@admin_required
def admin_payments_by_year(year):
    return redirect(url_for('admin_payments', year=year))


@app.route('/admin/payments/month/<int:year>/<int:month>')
@admin_required
def admin_payments_by_month(year, month):
    return redirect(url_for('admin_payments', year=year, month=month))


@app.route('/admin/payments/user/<int:user_id>')
@admin_required
def admin_payments_by_user(user_id):
    cursor = None
    try:
        cursor = mysql.connection.cursor()
        cursor.execute('''
            SELECT p.*, u.full_name, u.email,
                   pol.policy_name, pol.policy_number
            FROM payments p
            JOIN users u ON p.user_id = u.id
            JOIN user_policies up ON p.user_policy_id = up.id
            JOIN policies pol ON up.policy_id = pol.id
            WHERE p.user_id = %s
            ORDER BY p.payment_date DESC
        ''', (user_id,))
        payments = cursor.fetchall()
        return render_template('admin/payments_user.html', payments=payments, user_id=user_id)
    except Exception as e:
        flash(f'Error: {str(e)}', 'danger')
        return redirect(url_for('admin_payments'))
    finally:
        if cursor:
            cursor.close()

# ==================== LOGOUT ROUTES ====================

@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out successfully', 'success')
    return redirect(url_for('index'))

@app.route('/admin/logout')
def admin_logout():
    session.pop('admin_id', None)
    session.pop('admin_name', None)
    session.pop('role', None)
    flash('Admin logged out successfully', 'success')
    return redirect(url_for('index'))

# ==================== ERROR HANDLERS ====================

@app.errorhandler(404)
def page_not_found(e):
    return render_template('404.html'), 404

@app.errorhandler(500)
def internal_server_error(e):
    return render_template('500.html'), 500

if __name__ == '__main__':
    app.run(debug=True)