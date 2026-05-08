import sqlite3
import os
# REMOVE PANDAS FROM HERE
from io import BytesIO
from flask import Flask, render_template, request, redirect, url_for, session, flash, g, send_file
from functools import wraps
from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash
from openpyxl import Workbook  # Use this instead of pandas

# ... rest of your code (app = Flask(__name__), etc.)

app = Flask(__name__, static_folder="static", template_folder="templates")
app.secret_key = "supersecretkey"

# --- DATABASE CONFIGURATION ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, 'pharmacy.db')

def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
        # Enable Foreign Key support
        db.execute("PRAGMA foreign_keys = ON;")
    return db

@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

# --- NEW: AUDIT TRAIL LOGGING FUNCTION ---
def log_event(action, target_type=None, target_id=None, details=None):
    """
    Records local time directly from Python to avoid UTC timezone issues.
    """
    try:
        db = get_db()
        # This gets your computer's local time (e.g., East Africa Time)
        local_now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        
        user_id = session.get('user_id')
        username = session.get('username', 'System/Guest')
        ip_addr = request.remote_addr
        
        db.execute("""
            INSERT INTO audit_log (user_id, username, action, target_type, target_id, details, ip_address, timestamp)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (user_id, username, action, target_type, target_id, details, ip_addr, local_now))
        
        db.commit()
    except Exception as e:
        # We use print so a logging error doesn't stop the whole sale/process
        print(f"⚠️ Audit Log Error: {e}")

# --- SECURITY DECORATOR ---
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash("Please log in to access this page.", "warning")
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

# --- NEW: CONTEXT PROCESSOR FOR DASHBOARDS ---
@app.context_processor
def inject_now():
    """Provides current time to all templates automatically."""
    return {'current_time': datetime.now()}

# --- UNIFIED DATABASE INITIALIZATION ---
def init_db():
    """Builds all tables and ensures the schema matches the current requirements."""
    with app.app_context():
        db = get_db()
        
        # 1. USERS TABLE (Now with is_active)
        db.execute('''CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT, 
            email TEXT UNIQUE, 
            username TEXT UNIQUE, 
            password TEXT, 
            role TEXT,
            phone TEXT, 
            location TEXT,
            profile_pic TEXT DEFAULT 'default.png',
            is_active INTEGER DEFAULT 1)''')

        # --- CRITICAL FIX: MIGRATION FOR EXISTING DATABASES ---
        # This checks if your old table exists but is missing the new column
        try:
            db.execute("SELECT is_active FROM users LIMIT 1")
        except sqlite3.OperationalError:
            db.execute("ALTER TABLE users ADD COLUMN is_active INTEGER DEFAULT 1")
            db.commit()
            print(">>> Migration Success: Added 'is_active' column to users table.")

        # 2. SUPPLIERS TABLE
        db.execute('''CREATE TABLE IF NOT EXISTS suppliers (
            id INTEGER PRIMARY KEY AUTOINCREMENT, 
            name TEXT, 
            contact TEXT, 
            email TEXT)''')

        # 3. PROCUREMENT TABLE
        db.execute('''CREATE TABLE IF NOT EXISTS procurement (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            medicine_name TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            status TEXT DEFAULT 'Pending',
            requested_on DATE DEFAULT CURRENT_DATE,
            supplier TEXT)''')

        # 4. STOCK TABLE
        db.execute('''CREATE TABLE IF NOT EXISTS stock (
            id INTEGER PRIMARY KEY AUTOINCREMENT, 
            name TEXT, 
            supplier_name TEXT, 
            quantity INTEGER, 
            reorder_level INTEGER DEFAULT 5, 
            buy_price REAL, 
            sell_price REAL, 
            expiry_date TEXT, 
            mfg_date TEXT)''')

        # 5. SALES TABLE
        db.execute('''CREATE TABLE IF NOT EXISTS sales (
            id INTEGER PRIMARY KEY AUTOINCREMENT, 
            stock_id INTEGER, 
            quantity INTEGER, 
            total_price REAL, 
            date TEXT, 
            cashier_id INTEGER,
            FOREIGN KEY (stock_id) REFERENCES stock(id))''')

        # 6. REORDERS TABLE
        db.execute('''CREATE TABLE IF NOT EXISTS reorders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, 
            stock_id INTEGER, 
            quantity INTEGER, 
            status TEXT DEFAULT 'Pending', 
            date TEXT,
            FOREIGN KEY (stock_id) REFERENCES stock(id))''')
        
        # 7. MESSAGES TABLE
        db.execute('''CREATE TABLE IF NOT EXISTS messages (
             id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER NOT NULL,
            receiver_id INTEGER NOT NULL,
             message TEXT NOT NULL,
            timestamp DATETIME DEFAULT (datetime('now', 'localtime')),
            is_read INTEGER DEFAULT 0,
            FOREIGN KEY (sender_id) REFERENCES users(id),
            FOREIGN KEY (receiver_id) REFERENCES users(id))''')

        # 8. AUDIT LOG TABLE
        db.execute('''CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            username TEXT,
            action TEXT,
            target_type TEXT, 
            target_id INTEGER,
            details TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            ip_address TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id))''')

            # Create AI Queries Table
        db.execute('''CREATE TABLE IF NOT EXISTS ai_queries (
           id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            query TEXT NOT NULL,
            response TEXT NOT NULL,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id))''')
        
        # --- Add this inside your existing init_db() function ---
        db.execute('''CREATE TABLE IF NOT EXISTS ai_queries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            query TEXT NOT NULL,
            response TEXT NOT NULL,
            timestamp DATETIME DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (user_id) REFERENCES users(id))''')

        # 9. DEFAULT ADMIN CREATION
        admin_check = db.execute("SELECT * FROM users WHERE username=?", ("admin",)).fetchone()
        if not admin_check:
            db.execute('''
                INSERT INTO users (name, email, username, password, role, phone, location, is_active) 
                VALUES (?,?,?,?,?,?,?,1)''',
                ("Admin User", "admin@pharmacy.com", "admin", 
                 generate_password_hash("admin123"), "admin", "N/A", "Main Office")
            )
        
        db.commit()

# Call the function once after it is defined
init_db()

@app.route('/')
@login_required
def index():
    role = session.get('role')
    
    # Direct users to their ACTUAL homes
    if role == 'admin':
        return redirect(url_for('admin_dashboard'))
    elif role == 'cashier':
        return redirect(url_for('cashier_dashboard'))
    elif role == 'pharmacist':
        return redirect(url_for('pharmacist_dashboard'))
    
    # Safe fallback if role is missing
    session.clear()
    return redirect(url_for('login'))
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        try:
            username_input = request.form.get('username')
            password = request.form.get('password')

            if not username_input or not password:
                flash("Please provide both username and password.", "warning")
                return render_template('login.html')

            username = username_input.lower().strip()
            db = get_db()
            
            # Fetch the user
            user = db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()

            if user and check_password_hash(user['password'], password):
                
                # --- ROBUST STATUS CHECK ---
                # We convert the row to a dictionary to avoid "No item with that key" errors
                user_data = dict(user) 
                
                # Check if is_active exists in the data, default to 1 (Active) if missing
                status = user_data.get('is_active', 1) 
                
                if status == 0:
                    flash("Your account has been deactivated.", "danger")
                    return render_template('login.html')

                session.clear()
                session['user_id'] = user_data['id']
                session['username'] = user_data['username'] 
                session['role'] = user_data['role']
                session['name'] = user_data.get('name', 'User')

                log_event("Login", details=f"User {username} logged in")
                return redirect(url_for('index'))

            flash("Invalid username or password", "danger")

        except Exception as e:
            # This will now print the EXACT error to your terminal
            print(f"Detailed Login Error: {e}")
            flash("A system error occurred.", "danger")
            
    return render_template('login.html')

@app.route("/toggle_user_status/<int:user_id>")
@login_required
def toggle_user_status(user_id):
    if session.get('role') != 'admin':
        flash("Unauthorized!", "danger")
        return redirect(url_for('admin_dashboard'))

    db = get_db()
    # Check current status and ensure we aren't disabling a master admin by username
    user = db.execute("SELECT is_active, username FROM users WHERE id = ?", (user_id,)).fetchone()
    
    if not user:
        flash("User not found.", "danger")
        return redirect(url_for('manage_staff'))

    # Security: Prevent disabling the 'admin' account even if targeted by ID
    if user['username'] == 'admin':
        flash("The primary admin account cannot be disabled.", "warning")
        return redirect(url_for('manage_staff'))

    # Flip the status: if 1 set to 0, if 0 set to 1
    new_status = 0 if user['is_active'] == 1 else 1
    db.execute("UPDATE users SET is_active = ? WHERE id = ?", (new_status, user_id))
    db.commit()
    
    status_text = "Enabled" if new_status == 1 else "Disabled"
    flash(f"User {user['username']} has been {status_text}.", "success")
    
    # Audit log the action
    log_event(
        action="User Status Toggle",
        target_type="Users",
        target_id=user_id,
        details=f"Admin set {user['username']} to {status_text}"
    )
            
    return redirect(url_for('manage_staff'))
@app.route("/manage_staff", methods=["GET", "POST"])
@login_required
def manage_staff():
    # 1. Security Check
    if session.get('role') != 'admin':
        log_event("Unauthorized Access", "Security", details="Non-admin tried to access Manage Staff")
        flash("Access Denied: Admins Only", "danger")
        return redirect(url_for('admin_dashboard'))

    db = get_db()

    # 2. Handling Form Submission (Adding New Staff)
    if request.method == "POST":
        try:
            name = request.form.get("name")
            username = request.form.get("username").lower().strip()
            email = request.form.get("email").lower().strip()
            password = request.form.get("password")
            role = request.form.get("role").lower()
            phone = request.form.get("phone")
            location = request.form.get("location")
            profile_pic = "default.png" 

            # Hash the password
            hashed_pw = generate_password_hash(password)
            
            # Execute Insert (is_active defaults to 1 based on table schema)
            cursor = db.execute('''
                INSERT INTO users (name, email, username, password, role, phone, location, profile_pic, is_active) 
                VALUES (?,?,?,?,?,?,?,?,1)''',
                (name, email, username, hashed_pw, role, phone, location, profile_pic)
            )
            new_user_id = cursor.lastrowid
            
            # --- AUDIT LOG ---
            log_event(
                action="Staff Registered", 
                target_type="Users", 
                target_id=new_user_id, 
                details=f"Created {role} account for {username}"
            )
            
            db.commit()
            flash(f"Staff {username} successfully registered!", "success")
            
        except sqlite3.IntegrityError:
            flash("Error: Username or Email already exists!", "danger")
        except Exception as e:
            db.rollback()
            print(f"Staff Registration Error: {e}")
            flash(f"An unexpected error occurred.", "danger")

    # 3. Fetching Staff Data (ADDED: is_active column)
    staff_members = db.execute("""
        SELECT id, name, username, email, role, phone, location, profile_pic, is_active 
        FROM users 
        WHERE id != ?
    """, (session.get('user_id'),)).fetchall()

    return render_template("manage_staff.html", staff=staff_members)

@app.route('/messages', methods=['GET', 'POST'])
@login_required
def messages():
    db = get_db()
    current_user_id = session.get('user_id')

    if request.method == 'POST':
        receiver_id = request.form.get('receiver_id')
        msg_content = request.form.get('message')
        
        if msg_content and receiver_id:
            db.execute("INSERT INTO messages (sender_id, receiver_id, message) VALUES (?, ?, ?)",
                       (current_user_id, receiver_id, msg_content))
            db.commit()
            return redirect(url_for('messages', chat_with=receiver_id))

    # Get list of all staff members (Pharmacists and Cashiers) for the Admin to contact
    users = db.execute("SELECT id, name, role FROM users WHERE id != ?", (current_user_id,)).fetchall()

    # Get the chat history
    chat_history = db.execute("""
        SELECT m.*, u.name as sender_name 
        FROM messages m 
        JOIN users u ON m.sender_id = u.id 
        WHERE (m.receiver_id = ? OR m.sender_id = ?)
        ORDER BY timestamp ASC
    """, (current_user_id, current_user_id)).fetchall()

    return render_template('messages.html', users=users, chat_history=chat_history)

@app.route("/delete_staff/<int:id>")
@login_required
def delete_staff(id):
    # 1. SECURITY: Only Admins
    if session.get('role') != 'admin':
        log_event("Security Violation", "Users", target_id=id, details="Attempted unauthorized staff deletion")
        flash("Unauthorized! Access Denied.", "danger")
        return redirect(url_for('admin_dashboard'))

    # 2. SELF-DELETION PROTECTION
    if id == session.get('user_id'):
        flash("Action Denied: You cannot delete your own account.", "warning")
        return redirect(url_for('manage_staff'))

    db = get_db()
    
    try:
        # 3. VERIFY EXISTENCE (and capture name for the log)
        user = db.execute("SELECT username, name, role FROM users WHERE id = ?", (id,)).fetchone()
        
        if not user:
            flash("Error: Staff member not found.", "danger")
            return redirect(url_for('manage_staff'))

        # 4. EXECUTION
        db.execute("DELETE FROM users WHERE id = ?", (id,))
        
        # --- AUDIT LOG ---
        log_event(
            action="Staff Deleted", 
            target_type="Users", 
            target_id=id, 
            details=f"Permanently removed {user['role']} account: {user['username']}"
        )
        
        db.commit()
        flash(f"Staff member '{user['name']}' has been removed.", "success")

    except sqlite3.Error as e:
        db.rollback()
        print(f"Database Error: {e}")
        flash("Database error during deletion.", "danger")
        
    except Exception as e:
        db.rollback()
        print(f"Unexpected Error: {e}")
        flash("An unexpected system error occurred.", "danger")

    return redirect(url_for('manage_staff'))
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for('login'))
def get_counters():
    db = get_db()
    today = datetime.now().strftime("%Y-%m-%d")

    sales_res = db.execute("SELECT COUNT(*) FROM sales WHERE date=?", (today,)).fetchone()
    sales_today = sales_res[0] if sales_res else 0

    low_res = db.execute("SELECT COUNT(*) FROM stock WHERE quantity <= reorder_level").fetchone()
    low_stock = low_res[0] if low_res else 0

    sup_res = db.execute("SELECT COUNT(*) FROM suppliers").fetchone()
    suppliers_count = sup_res[0] if sup_res else 0

    exp_res = db.execute("SELECT COUNT(*) FROM stock WHERE expiry_date <= ?", (today,)).fetchone()
    expired = exp_res[0] if exp_res else 0

    return [sales_today, low_stock, suppliers_count, expired]

@app.route('/admin_dashboard')
@login_required
def admin_dashboard():
    # 1. Security Check
    if session.get('role') != 'admin':
        flash("Unauthorized access! Admin privileges required.", "danger")
        return redirect(url_for('login'))

    db = get_db()
    
    try:
        # --- COUNTER LOGIC (Top Cards) ---
        
        # 1. Sales Today: Uses date() to handle timestamps correctly
        rev_res = db.execute("""
            SELECT SUM(total_price) FROM sales 
            WHERE date(date) = date('now', 'localtime')
        """).fetchone()
        revenue = rev_res[0] if rev_res and rev_res[0] else 0
        
        # 2. Low Stock: Based on individual reorder levels
        low_stock_res = db.execute("SELECT COUNT(*) FROM stock WHERE quantity <= reorder_level").fetchone()
        low_stock = low_stock_res[0] if low_stock_res else 0
        
        # 3. Total Suppliers
        try:
            sup_res = db.execute("SELECT COUNT(*) FROM suppliers").fetchone()
            total_suppliers = sup_res[0] if sup_res else 0
        except sqlite3.OperationalError:
            total_suppliers = 0 
            
        # 4. FIXED: Expired Items (Synchronized with your /expiry route)
        # Using julianday ensures that items expiring TODAY (<= 0) are correctly counted.
        exp_res = db.execute("""
            SELECT COUNT(*) FROM stock 
            WHERE (julianday(expiry_date) - julianday('now', 'localtime')) <= 0
        """).fetchone()
        expired_items = exp_res[0] if exp_res else 0

        # --- CHART LOGIC (Sales Performance Trend) ---
        
        # Uses date(date) for grouping to prevent duplicate entries for different times
        sales_trend = db.execute("""
            SELECT date(date) as sale_day, SUM(total_price) as daily_total 
            FROM sales 
            WHERE date(date) >= date('now', '-7 days', 'localtime')
            GROUP BY sale_day 
            ORDER BY sale_day ASC
        """).fetchall()

        chart_labels = [row['sale_day'] for row in sales_trend]
        chart_data = [row['daily_total'] for row in sales_trend]

    except Exception as e:
        # Log the specific error to your terminal for debugging
        print(f"Dashboard SQL Error: {e}")
        flash("Error loading some dashboard data.", "warning")
        revenue, low_stock, total_suppliers, expired_items = 0, 0, 0, 0
        chart_labels, chart_data = [], []

    # Keeping your original counters list format for the HTML template
    # index 0: Revenue, 1: Low Stock, 2: Suppliers, 3: Expired Items
    counters = [revenue, low_stock, total_suppliers, expired_items]
    
    return render_template('admin_dashboard.html', 
                            counters=counters, 
                            labels=chart_labels, 
                            values=chart_data)
@app.route('/cashier_dashboard')
@login_required
def cashier_dashboard():
    # 1. SECURITY: Role Check
    if session.get('role') not in ['cashier', 'admin', 'pharmacist']:
        flash("Unauthorized access!", "danger")
        return redirect(url_for('login'))

    db = get_db()
    user_id = session.get("user_id")
    
    name = "Cashier"
    today_sales = 0
    total_stock = 0
    expired_count = 0
    recent_sales = []

    try:
        # 2. Get Cashier Name
        user = db.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
        if user:
            name = user['username']

        # 3. Calculate "Sales Today"
        # Note: Ensure your 'sales' table has 'cashier_id'. If it fails, change to 'user_id'
        try:
            res = db.execute("""
                SELECT SUM(total_price) FROM sales 
                WHERE cashier_id = ? AND date(date) = date('now', 'localtime')
            """, (user_id,)).fetchone()
            today_sales = res[0] if res and res[0] else 0
        except sqlite3.Error as e:
            print(f"Sales Query Error: {e}")

        # 4. Calculate "Available Stock"
        try:
            res = db.execute("SELECT SUM(quantity) FROM stock").fetchone()
            total_stock = res[0] if res and res[0] else 0
        except sqlite3.Error as e:
            print(f"Stock Query Error: {e}")

        # 5. Calculate "Expired Alert"
        try:
            res = db.execute("""
                SELECT COUNT(*) FROM stock 
                WHERE date(expiry_date) <= date('now', 'localtime')
            """).fetchone()
            expired_count = res[0] if res else 0
        except sqlite3.Error as e:
            print(f"Expiry Query Error: {e}")

        # 6. Fetch Recent Sales
        # This matches your HTML: sale.id, sale.med_name, sale.quantity, sale.total_price
        try:
            recent_sales = db.execute("""
                SELECT s.id, st.name as med_name, s.quantity, s.total_price 
                FROM sales s
                JOIN stock st ON s.stock_id = st.id
                WHERE s.cashier_id = ?
                ORDER BY s.id DESC LIMIT 10
            """, (user_id,)).fetchall()
        except sqlite3.Error as e:
            print(f"Recent Sales Query Error: {e}")
            # Fallback if JOIN fails: fetch directly from sales
            recent_sales = db.execute("SELECT id, med_name, quantity, total_price FROM sales WHERE cashier_id = ? ORDER BY id DESC LIMIT 10", (user_id,)).fetchall()

    except Exception as e:
        print(f"General Dashboard Error: {e}")
        flash("Error loading dashboard data.", "warning")

    # Pack counters to match your HTML indices: 
    # counters[0] = Sales, counters[1] = Stock, counters[3] = Expired
    counters = [today_sales, total_stock, 0, expired_count]

    return render_template('cashier_dashboard.html', 
                           name=name, 
                           counters=counters, 
                           recent_sales=recent_sales)
@app.route("/view_invoice/<int:id>")
@login_required
def view_invoice(id):
    db = get_db()
    try:
        # Fetch the sale record
        sale = db.execute("""
            SELECT s.*, u.username as cashier_name 
            FROM sales s 
            LEFT JOIN users u ON s.cashier_id = u.id 
            WHERE s.id = ?
        """, (id,)).fetchone()

        if not sale:
            flash("Invoice not found.", "warning")
            return redirect(url_for('cashier_dashboard'))

        # Check your 'stock' table column names. 
        # If it's not 'price', change 'price' below to 'selling_price' or 'unit_price'
        medicine = db.execute("SELECT name FROM stock WHERE id = ?", (sale['stock_id'],)).fetchone()
        
        # Calculate unit price from the sale if database column is missing
        unit_price = sale['total_price'] / sale['quantity'] if sale['quantity'] > 0 else 0

        invoice_data = {
            'id': sale['id'],
            'cashier': sale['cashier_name'] if sale['cashier_name'] else "Staff",
            'date': sale['date'],
            'total': sale['total_price'],
            'products': [{
                'name': medicine['name'] if medicine else "Medicine Item",
                'quantity': sale['quantity'],
                'price': unit_price, # We use the calculated price here to avoid 'no such column' error
                'total': sale['total_price']
            }]
        }

        return render_template("invoice.html", invoice=invoice_data)

    except Exception as e:
        print(f"CRITICAL ERROR: {e}")
        flash("System error generating invoice. Contact Admin.", "danger")
        return redirect(url_for('cashier_dashboard'))
@app.route('/suppliers')
@login_required
def suppliers():
    # 1. SECURITY: Only Admins and Pharmacists usually manage vendor relations
    if session.get('role') not in ['admin', 'pharmacist']:
        flash("Access Denied! You do not have permission to view vendor records.", "danger")
        return redirect(url_for('admin_dashboard'))

    db = get_db()
    
    try:
        # 2. FETCH DATA: Get all suppliers ordered alphabetically
        all_suppliers = db.execute("SELECT * FROM suppliers ORDER BY name ASC").fetchall()
        
        # 3. EMPTY STATE CHECK
        if not all_suppliers:
            flash("No suppliers found in the database. Please add your first vendor.", "info")

    except sqlite3.OperationalError as e:
        # This handles the case where the 'suppliers' table hasn't been created yet
        print(f"Database Error: {e}")
        flash("The Supplier database table is missing. Please contact the system developer.", "danger")
        all_suppliers = []
        
    except Exception as e:
        # Catch-all for unexpected connection issues
        print(f"Unexpected Dashboard Error: {e}")
        flash("An unexpected error occurred while loading the supplier list.", "warning")
        all_suppliers = []

    # 4. RENDER
    return render_template('suppliers.html', suppliers=all_suppliers)
@app.route("/delete_supplier/<int:id>")
@login_required
def delete_supplier(id):
    # 1. SECURITY: Only Admins can delete suppliers
    if session.get('role') != 'admin':
        log_event("Security Violation", "Suppliers", target_id=id, details="Unauthorized attempt to delete supplier")
        flash("Unauthorized! Access Denied.", "danger")
        return redirect(url_for('suppliers'))

    db = get_db()
    
    try:
        # 2. Fetch the supplier name first (for the log and success message)
        supplier = db.execute("SELECT name FROM suppliers WHERE id = ?", (id,)).fetchone()
        
        if supplier:
            supplier_name = supplier['name']
            
            # 3. Perform the deletion
            db.execute("DELETE FROM suppliers WHERE id = ?", (id,))
            
            # --- AUDIT LOG ---
            log_event(
                action="Delete Action", 
                target_type="Suppliers", 
                target_id=id, 
                details=f"Permanently removed supplier: {supplier_name}"
            )
            
            db.commit()
            flash(f"Supplier '{supplier_name}' has been successfully removed.", "success")
        else:
            flash("Error: Supplier not found.", "danger")

    except Exception as e:
        db.rollback()
        print(f"Delete Supplier Error: {e}")
        log_event("System Error", "Suppliers", target_id=id, details=f"Database error during deletion: {str(e)}")
        flash("An error occurred while trying to remove the supplier.", "danger")
        
    return redirect(url_for('suppliers'))


@app.route("/add_supplier", methods=["GET", "POST"])
@login_required
def add_supplier():
    # 1. SECURITY Check
    if session.get('role') != 'admin':
        log_event("Unauthorized Access", "Suppliers", details="Non-admin tried to access Add Supplier page")
        flash("Unauthorized! Only administrators can register new suppliers.", "danger")
        return redirect(url_for('admin_dashboard'))

    if request.method == "POST":
        db = get_db()
        
        name = request.form.get("name")
        contact = request.form.get("contact")
        email = request.form.get("email").lower().strip()

        # 2. BASIC VALIDATION
        if not name or not contact or not email:
            flash("All fields (Name, Contact, Email) are required.", "warning")
            return render_template("add_supplier.html")

        try:
            # 3. EXECUTION
            cursor = db.execute("""
                INSERT INTO suppliers (name, contact, email) 
                VALUES (?, ?, ?)
            """, (name, contact, email))
            
            new_supplier_id = cursor.lastrowid
            
            # --- AUDIT LOG ---
            log_event(
                action="Supplier Added", 
                target_type="Suppliers", 
                target_id=new_supplier_id, 
                details=f"Registered new supplier: {name} ({email})"
            )
            
            db.commit()
            flash(f"Supplier '{name}' has been added successfully!", "success")
            return redirect(url_for("suppliers"))

        except sqlite3.IntegrityError:
            db.rollback()
            flash("Error: A supplier with this email already exists.", "danger")
        except Exception as e:
            db.rollback()
            print(f"Add Supplier Error: {e}")
            flash("An unexpected error occurred. Please try again.", "danger")

    return render_template("add_supplier.html")
@app.route("/delete_stock/<int:id>")
@login_required
def delete_stock(id):
    # 1. SECURITY Check
    if session.get('role') not in ['admin', 'pharmacist']:
        log_event("Unauthorized Access", "Stock", target_id=id, details="Attempted to delete stock without permission")
        flash("Unauthorized! You do not have permission to delete inventory items.", "danger")
        return redirect(url_for('manage_stock'))

    db = get_db()
    
    try:
        # 2. VERIFY EXISTENCE (and capture name for the log)
        item = db.execute("SELECT name FROM stock WHERE id = ?", (id,)).fetchone()
        
        if not item:
            flash("Error: The medicine you are trying to delete was not found.", "warning")
            return redirect(url_for('manage_stock'))

        # 3. EXECUTION
        db.execute("DELETE FROM stock WHERE id = ?", (id,))
        
        # --- AUDIT LOG ---
        log_event(
            action="Inventory Removed", 
            target_type="Stock", 
            target_id=id, 
            details=f"Permanently deleted medicine: {item['name']}"
        )
        
        db.commit()
        flash(f"Medicine '{item['name']}' removed from inventory successfully.", "success")

    except sqlite3.IntegrityError:
        # 4. RELATIONSHIP PROTECTION (Foreign Key Constraint)
        db.rollback() 
        log_event("Restricted Action", "Stock", target_id=id, details=f"Delete failed: {item['name']} is linked to sales records.")
        flash(f"Cannot delete '{item['name']}'! It is linked to existing sales records. Professionally, you should set its quantity to 0 or 'Archive' it instead.", "danger")
        
    except Exception as e:
        db.rollback()
        print(f"Delete Stock Error: {e}")
        log_event("System Error", "Stock", target_id=id, details=f"Error during deletion: {str(e)}")
        flash("An unexpected error occurred while trying to delete the item.", "danger")
    
    return redirect(url_for('manage_stock'))


@app.route("/edit_stock/<int:id>", methods=["GET", "POST"])
@login_required
def edit_stock(id):
    db = get_db()
    
    if request.method == "POST":
        try:
            name = request.form.get("name")
            qty = request.form.get("quantity", 0)
            reorder = request.form.get("reorder_level", 5)
            mfg = request.form.get("mfg_date")
            expiry = request.form.get("expiry_date")
            
            # Use aggressive cleaning for price inputs
            raw_buy = str(request.form.get("buy_price", "0")).replace(',', '').strip()
            raw_sell = str(request.form.get("sell_price", "0")).replace(',', '').strip()
            
            buy_p = float(raw_buy) if raw_buy else 0.0
            sell_p = float(raw_sell) if raw_sell else 0.0

            # 3. Update Database
            db.execute('''
                UPDATE stock 
                SET name = ?, 
                    quantity = ?, 
                    reorder_level = ?, 
                    mfg_date = ?, 
                    expiry_date = ?, 
                    buy_price = ?, 
                    sell_price = ? 
                WHERE id = ?
            ''', (name, qty, reorder, mfg, expiry, buy_p, sell_p, id))
            
            # --- AUDIT LOG ---
            log_event(
                action="Inventory Updated", 
                target_type="Stock", 
                target_id=id, 
                details=f"Updated details for {name}. New stock: {qty}, New Price: {sell_p} TSH"
            )
            
            db.commit()
            flash(f"Update Success! Retail is now TSH {sell_p:,.0f}", "success")
            return redirect(url_for('manage_stock'))

        except Exception as e:
            db.rollback()
            print(f"Update Error: {e}")
            log_event("System Error", "Stock", target_id=id, details=f"Error during update: {str(e)}")
            flash("Failed to update stock. Please check your inputs.", "danger")

    item = db.execute("SELECT * FROM stock WHERE id = ?", (id,)).fetchone()
    if not item:
        flash("Medicine not found.", "danger")
        return redirect(url_for('manage_stock'))
        
    return render_template("edit_stock.html", item=item)

@app.route("/edit_supplier/<int:id>", methods=["GET", "POST"])
@login_required
def edit_supplier(id):
    # 1. SECURITY: Only allow Admins to edit supplier data
    if session.get('role') != 'admin':
        log_event("Unauthorized Access", "Suppliers", target_id=id, details="Attempted to edit supplier without Admin privileges")
        flash("Unauthorized! Only administrators can edit supplier records.", "danger")
        return redirect(url_for("admin_dashboard"))

    db = get_db()
    
    if request.method == "POST":
        # 2. INPUT RETRIEVAL & CLEANING
        name = request.form.get("name")
        contact = request.form.get("contact")
        email = request.form.get("email").lower().strip()

        # 3. BASIC VALIDATION
        if not name or not contact:
            flash("Name and Contact fields are required.", "warning")
            return redirect(url_for("edit_supplier", id=id))

        try:
            # 4. EXECUTION
            db.execute("""
                UPDATE suppliers 
                SET name=?, contact=?, email=? 
                WHERE id=?
            """, (name, contact, email, id))
            
            # --- AUDIT LOG ---
            log_event(
                action="Supplier Updated", 
                target_type="Suppliers", 
                target_id=id, 
                details=f"Updated details for {name} ({email})"
            )
            
            db.commit()
            flash(f"Supplier '{name}' updated successfully.", "success")
            return redirect(url_for("suppliers"))

        except sqlite3.IntegrityError:
            db.rollback()
            flash("Error: This email address is already assigned to another supplier.", "danger")
        except Exception as e:
            db.rollback()
            print(f"Update Error: {e}")
            log_event("System Error", "Suppliers", target_id=id, details=f"Error during supplier update: {str(e)}")
            flash("An unexpected error occurred while updating the record.", "danger")

    # 5. FETCH DATA FOR THE FORM (GET Request)
    supplier = db.execute("SELECT * FROM suppliers WHERE id=?", (id,)).fetchone()
    
    if not supplier:
        flash("Supplier not found.", "warning")
        return redirect(url_for("suppliers"))

    return render_template("edit_supplier.html", supplier=supplier)


@app.route("/manage_stock")
@login_required
def manage_stock():
    # 1. Check permissions
    if session.get('role') not in ['admin', 'pharmacist']:
        flash("Access denied!", "danger")
        return redirect(url_for('admin_dashboard'))

    db = get_db()
    try:
        # 2. Query matching your init_db schema
        # We use 'General' AS category as a placeholder since it's not in your DB
        query = """
            SELECT 
                id, 
                name, 
                supplier_name, 
                quantity, 
                reorder_level, 
                'General' AS category, 
                sell_price, 
                expiry_date 
            FROM stock 
            ORDER BY name ASC
        """
        items = db.execute(query).fetchall()
        
        # 3. Handle the low stock alert
        low_stock_row = db.execute("SELECT COUNT(*) FROM stock WHERE quantity <= reorder_level").fetchone()
        low_stock_count = low_stock_row[0] if low_stock_row else 0
        
        return render_template("manage_stock.html", 
                               items=items, 
                               low_stock_count=low_stock_count)

    except Exception as e:
        # This will print the EXACT error in your terminal if it fails again
        print(f"DEBUG ERROR: {e}")
        flash(f"Database Error: {str(e)}", "danger")
        return redirect(url_for('admin_dashboard'))
    
@app.route("/add_stock", methods=["GET", "POST"])
@login_required
def add_stock():
    # 1. SECURITY Check: Allows both Admin and Pharmacist
    if session.get('role') not in ['admin', 'pharmacist']:
        log_event("Unauthorized Access", "Stock", details=f"User {session.get('username')} attempted to add stock")
        flash("Unauthorized! You do not have permission to add inventory.", "danger")
        return redirect(url_for('admin_dashboard'))

    db = get_db()
    
    if request.method == "POST":
        try:
            # Data Retrieval
            name = request.form["name"].strip()
            supplier = request.form["supplier_name"]
            qty = int(request.form["quantity"])
            reorder = int(request.form["reorder_level"])
            buy = float(request.form["buy_price"])
            sell = float(request.form["sell_price"])
            exp_str = request.form["expiry_date"]
            mfg_str = request.form["mfg_date"]

            # --- NUMERICAL VALIDATIONS ---
            if qty < 0 or reorder < 0:
                flash("Quantity and Reorder Level cannot be negative!", "danger")
                return redirect(url_for("add_stock"))
                
            if buy <= 0 or sell <= 0:
                flash("Prices must be greater than zero!", "danger")
                return redirect(url_for("add_stock"))

            # --- DATE VALIDATIONS ---
            mfg_date = datetime.strptime(mfg_str, '%Y-%m-%d')
            exp_date = datetime.strptime(exp_str, '%Y-%m-%d')
            
            if exp_date <= mfg_date:
                flash("Expiry date must be after the Manufacture date!", "danger")
                return redirect(url_for("add_stock"))

            # --- DUPLICATE CHECK ---
            if db.execute("SELECT id FROM stock WHERE name = ?", (name,)).fetchone():
                flash(f"Medicine '{name}' already exists. Please update the existing record instead.", "warning")
                return redirect(url_for("add_stock"))

            # --- EXECUTION ---
            cursor = db.execute('''
                INSERT INTO stock (name, supplier_name, quantity, reorder_level, buy_price, sell_price, expiry_date, mfg_date) 
                VALUES (?,?,?,?,?,?,?,?)
            ''', (name, supplier, qty, reorder, buy, sell, exp_str, mfg_str))
            
            new_item_id = cursor.lastrowid

            # --- AUDIT LOG ---
            # Added role-specific info to the details for better tracking
            log_event(
                action="Inventory Added", 
                target_type="Stock", 
                target_id=new_item_id, 
                details=f"{session.get('role').capitalize()} ({session.get('username')}) added {qty} units of {name}"
            )

            db.commit()
            flash(f"Product '{name}' added successfully!", "success")
            return redirect(url_for("manage_stock"))

        except ValueError as e:
            flash("Invalid input format! Please check your numbers and dates.", "danger")
            return redirect(url_for("add_stock"))
            
        except Exception as e:
            db.rollback()
            log_event("System Error", "Stock", details=f"Database error in add_stock: {str(e)}")
            flash("An unexpected error occurred. Please try again.", "danger")
    
    # GET Request: Fetch suppliers for the dropdown
    suppliers_list = db.execute("SELECT name FROM suppliers ORDER BY name ASC").fetchall()
    return render_template("add_stock.html", suppliers=suppliers_list)
@app.route("/sell", methods=["GET", "POST"])
@login_required
def sell():
    # 1. Permission & Session Setup
    allowed_roles = ['admin', 'cashier', 'pharmacist']
    current_role = session.get('role')
    
    if current_role not in allowed_roles:
        flash("Unauthorized access! Please login with correct credentials.", "danger")
        return redirect(url_for('index'))

    db = get_db()
    
    # 2. Handling the Sale (POST)
    if request.method == "POST":
        stock_id = request.form.get("stock_id")
        qty_val = request.form.get("quantity")

        # Basic Validation
        if not stock_id or not qty_val:
            flash("Missing information. Please select an item and quantity.", "warning")
            return redirect(url_for('sell'))

        try:
            qty = int(qty_val)
            item = db.execute("SELECT * FROM stock WHERE id = ?", (stock_id,)).fetchone()

            if not item:
                flash("Medicine not found in inventory.", "danger")
                return redirect(url_for('sell'))

            if item['quantity'] < qty:
                flash(f"Insufficient stock! Only {item['quantity']} units remaining.", "warning")
                return redirect(url_for('sell'))

            # Calculations
            total_price = float(qty * item['sell_price'])
            sale_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            # --- DATABASE TRANSACTION ---
            # Update stock level
            db.execute("UPDATE stock SET quantity = quantity - ? WHERE id = ?", (qty, stock_id))
            
            # Record the sale
            db.execute('''INSERT INTO sales (stock_id, quantity, total_price, date, cashier_id) 
                          VALUES (?, ?, ?, ?, ?)''', 
                       (stock_id, qty, total_price, sale_timestamp, session.get("user_id")))
            
            # If everything is successful, commit
            db.commit()
            
            flash(f"Sale successful! Total: {total_price:,.0f} TSH", "success")
            return redirect(url_for("sell"))

        except ValueError:
            flash("Invalid quantity. Please enter a whole number.", "danger")
            return redirect(url_for('sell'))
        
        except Exception as e:
            # CRITICAL: Rollback changes if any part of the transaction fails
            db.rollback()
            print(f"Transaction Error: {e}") # For developer logs
            flash("A system error occurred while processing the sale. Please try again.", "danger")
            return redirect(url_for('sell'))

    # 3. GET Request Logic
    try:
        items = db.execute("SELECT id, name, quantity, sell_price FROM stock WHERE quantity > 0").fetchall()
        return render_template("sell.html", 
                               stock_items=items, 
                               role=current_role, 
                               name=session.get('name'))
    except Exception as e:
        print(f"Loading Error: {e}")
        flash("Could not load inventory data.", "danger")
        return redirect(url_for('index'))
@app.route('/reorder', methods=['GET', 'POST'])
@login_required
def reorder():
    # 1. SECURITY: Only Pharmacists and Admins should manage procurement
    if session.get('role') not in ['admin', 'pharmacist']:
        flash("Unauthorized! You do not have permission to place orders.", "danger")
        return redirect(url_for('admin_dashboard'))

    db = get_db()

    if request.method == 'POST':
        # 2. DATA RETRIEVAL & TYPE CONVERSION
        med_name = request.form.get('medicine_name')
        qty_raw = request.form.get('quantity')
        supplier = request.form.get('supplier_name')

        # 3. INPUT VALIDATION
        if not med_name or not qty_raw or not supplier:
            flash("All fields are required to place an order.", "warning")
            return redirect(url_for('reorder'))

        try:
            qty = int(qty_raw) # Ensure it's a valid number
            if qty <= 0:
                flash("Quantity must be greater than zero.", "warning")
                return redirect(url_for('reorder'))

            # 4. DATABASE EXECUTION
            db.execute("""
                INSERT INTO procurement (medicine_name, quantity, supplier, status, requested_on) 
                VALUES (?, ?, ?, 'Pending', DATE('now'))
            """, (med_name, qty, supplier))
            db.commit()
            
            flash(f"Order for {med_name} ({qty} units) placed successfully!", "success")
            return redirect(url_for('order_history'))

        except ValueError:
            flash("Invalid quantity format. Please enter a whole number.", "danger")
        except sqlite3.Error as e:
            print(f"Procurement Error: {e}")
            flash("Failed to save the order to the database.", "danger")
            db.rollback() # Undo any partial changes

    # 5. GET REQUEST LOGIC (Fetching data for the form)
    try:
        # Pre-select items that are actually low for the dropdown
        low_items = db.execute("SELECT * FROM stock WHERE quantity <= reorder_level").fetchall()
        # Fetch suppliers list for the dropdown
        suppliers = db.execute("SELECT name FROM suppliers ORDER BY name ASC").fetchall()
    except sqlite3.OperationalError:
        low_items, suppliers = [], []
        flash("System Error: Inventory tables appear to be missing.", "danger")

    return render_template('reorder.html', low_items=low_items, suppliers=suppliers)
@app.route("/complete_reorder/<int:order_id>")
@login_required
def complete_reorder(order_id):
    # 1. SECURITY Check: Verify that the user is an Admin or Pharmacist
    if session.get('role') not in ['admin', 'pharmacist']:
        log_event("Unauthorized Action", "Procurement", target_id=order_id, 
                  details=f"User {session.get('username')} attempted to finalize order without permission")
        flash("Unauthorized! Access Denied.", "danger")
        return redirect(url_for('order_history'))

    db = get_db()
    
    try:
        # 2. Fetch the order details
        order = db.execute("SELECT * FROM procurement WHERE id = ?", (order_id,)).fetchone()
        
        if not order:
            flash(f"Order #{order_id} not found in database.", "danger")
            return redirect(url_for('order_history'))

        # Check if already stocked to prevent double-entry (Crucial for data integrity)
        if order['status'] == 'Stocked':
            flash("This order has already been added to stock.", "info")
            return redirect(url_for('order_history'))

        med_name = order['medicine_name']
        qty = order['quantity']

        # 3. Update Stock (Case-insensitive match with LOWER and TRIM)
        # Using a single transaction for both updates
        cursor = db.execute("""
            UPDATE stock 
            SET quantity = quantity + ? 
            WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))
        """, (qty, med_name))

        if cursor.rowcount == 0:
            # Item exists in procurement but not in stock table
            log_event("Stock Sync Error", "Procurement", target_id=order_id, 
                      details=f"Item '{med_name}' missing from stock table during receiving")
            flash(f"Error: '{med_name}' is not in your Stock list. Add it manually first!", "warning")
            return redirect(url_for('order_history'))

        # 4. Finalize Procurement Status
        db.execute("UPDATE procurement SET status = 'Stocked' WHERE id = ?", (order_id,))
        
        # --- AUDIT LOG ---
        # Identifying the specific user and role who processed the shipment
        current_user = session.get('username')
        current_role = session.get('role').capitalize()
        
        log_event(
            action="Reorder Completed", 
            target_type="Procurement", 
            target_id=order_id, 
            details=f"{current_role} ({current_user}) received {qty} units of {med_name}."
        )
        
        db.commit()
        flash(f"Success! {qty} units of {med_name} added to inventory.", "success")
            
    except Exception as e:
        db.rollback()
        print(f"Procurement Completion Error: {e}")
        log_event("System Error", "Procurement", target_id=order_id, details=f"Error finalizing order: {str(e)}")
        flash("An unexpected error occurred while updating stock.", "danger")
        
    return redirect(url_for('order_history'))
@app.route("/check_db")
def check_db():
    db = get_db()
    # Check procurement table
    proc = db.execute("SELECT * FROM procurement").fetchall()
    # Check stock table
    stk = db.execute("SELECT * FROM stock").fetchall()
    
    return {
        "procurement_rows": [dict(row) for row in proc],
        "stock_rows": [dict(row) for row in stk]
    }
@app.route("/export_inventory")
@login_required
def export_inventory():
    if session.get('role') not in ['admin', 'pharmacist', 'cashier']:
        flash("Unauthorized access.", "danger")
        return redirect(url_for('manage_stock'))

    try:
        db = get_db()
        # Using the exact column names from your init_db()
        query = """
            SELECT 
                id AS 'Ref ID',
                name AS 'Medicine Name', 
                supplier_name AS 'Supplier', 
                quantity AS 'Stock Qty', 
                reorder_level AS 'Min Level',
                sell_price AS 'Retail Price (TSH)', 
                expiry_date AS 'Expiry Date'
            FROM stock
        """
        
        # Read data into pandas
        import pandas as pd
        from io import BytesIO
        from datetime import datetime
        
        df = pd.read_sql_query(query, db)

        # Generate the Excel file in memory
        output = BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='Current Stock')
        output.seek(0)

        return send_file(
            output, 
            download_name=f"Stock_Report_{datetime.now().strftime('%Y-%m-%d')}.xlsx", 
            as_attachment=True,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

    except Exception as e:
        print(f"EXPORT ERROR: {e}")
        flash(f"Export failed: {str(e)}", "danger")
        # CRITICAL: This return ensures the function always sends a valid response
        return redirect(url_for('manage_stock'))
    # ... (the rest of the export code I gave you earlier)
from datetime import datetime
from flask import render_template, request, session, redirect, url_for, flash
# If using a real API, you would import it here: e.g., from openai import OpenAI

@app.route("/inventory_view")
@login_required
def inventory_view():
    if session.get('role') not in ['admin', 'pharmacist', 'cashier']:
        flash("Unauthorized access.", "danger")
        return redirect(url_for('index'))

    db = get_db()
    
    try:
        # Use * to fetch all columns if you aren't sure of the names
        # Or ensure these names match your 'stock' table exactly
        cursor = db.execute("SELECT * FROM stock ORDER BY name ASC")
        inventory_data = cursor.fetchall()

        # Debugging: This will print the column names to your terminal
        # so you can see exactly what they are called in the database
        if inventory_data:
            print(f"Database Columns: {inventory_data[0].keys()}")

        return render_template('inventory_view.html', items=inventory_data)

    except Exception as e:
        # This will print the EXACT error to your terminal (e.g., "no such column: sell_price")
        print(f"DATABASE ERROR: {e}")
        flash(f"Error: {str(e)}", "danger")
        return redirect(url_for('cashier_dashboard'))
from openpyxl import Workbook

@app.route("/export_sales")
@login_required
def export_sales():
    db = get_db()
    try:
        # Fetching ALL columns (*) avoids the "no such column" error entirely
        sales_data = db.execute("SELECT * FROM sales").fetchall()

        if not sales_data:
            flash("No sales records found to export.", "warning")
            return redirect(url_for('cashier_dashboard'))

        wb = Workbook()
        ws = wb.active
        ws.title = "Sales Report"

        # Dynamically get column names from the database result
        # This automatically finds if it's 'med_name', 'name', or 'medicine'
        headers = sales_data[0].keys()
        ws.append(list(headers))

        # Add the data rows
        for row in sales_data:
            ws.append(list(row))

        output = BytesIO()
        wb.save(output)
        output.seek(0)

        return send_file(
            output,
            download_name=f"Pharmacy_Sales_{datetime.now().strftime('%Y-%m-%d')}.xlsx",
            as_attachment=True,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    except Exception as e:
        print(f"UNIVERSAL EXPORT ERROR: {e}")
        flash(f"Export failed: {str(e)}", "danger")
        return redirect(url_for('cashier_dashboard'))

# REMOVE THIS: import google.generativeai as genai
# 1. Change your import at the top
from google import genai

# 2. Replace genai.configure(...) with this Client setup
client = genai.Client(api_key="AIzaSyAlbuf_QzDQRoyoCSllklIo2rR7NkqAkwM")

# 3. When you generate content in your route, use this syntax:
# response = client.models.generate_content(model="gemini-2.0-flash", contents=user_query)
@app.route('/pharmacist_dashboard', methods=['GET', 'POST'])
@login_required
def pharmacist_dashboard():
    # 1. SECURITY: Keep existing Role Check
    if session.get('role') not in ['pharmacist', 'admin']:
        flash("Unauthorized access!", "danger")
        return redirect(url_for('index'))

    db = get_db()
    user_id = session.get("user_id")
    
    # 2. AI QUERY HANDLER (POST)
    if request.method == 'POST' and 'ai_query' in request.form:
        query_text = request.form.get('ai_query').strip()
        
        if query_text:
            try:
                # CHANGED: Switched to 1.5-flash for better free-tier stability
                response = client.models.generate_content(
                    model="gemini-1.5-flash", 
                    contents=f"You are a clinical pharmacy expert. Respond concisely to: {query_text}"
                )
                ai_answer = response.text
                
                # Save to your existing ai_queries table
                db.execute(
                    "INSERT INTO ai_queries (user_id, query, response, timestamp) VALUES (?, ?, ?, ?)",
                    (user_id, query_text, ai_answer, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                )
                db.commit()
                flash("AI Consultation updated.", "success")
                
            except Exception as e:
                error_msg = str(e)
                print(f"AI System Error: {error_msg}")
                
                # ADDED: Specific check for Rate Limits (Error 429)
                if "429" in error_msg or "RESOURCE_EXHAUSTED" in error_msg:
                    flash("AI is busy (Rate Limit). Please wait 30 seconds before asking again.", "info")
                else:
                    flash("AI Service is currently offline. Please verify your API Key.", "warning")

    # 3. DASHBOARD DATA (Preserving all counters)
    user = db.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
    name = user['username'] if user else "Pharmacist"

    # [0] Sales Today
    sales_today = db.execute("""
        SELECT SUM(total_price) FROM sales 
        WHERE date(date) = date('now', 'localtime')
    """).fetchone()[0] or 0

    # [1] Total Unique Stock Items
    stock_count = db.execute("SELECT COUNT(*) FROM stock").fetchone()[0] or 0

    # [2] Total Suppliers
    try:
        supplier_count = db.execute("SELECT COUNT(*) FROM suppliers").fetchone()[0] or 0
    except:
        supplier_count = 0 

    # [3] Expired Items
    expired_count = db.execute("""
        SELECT COUNT(*) FROM stock 
        WHERE date(expiry_date) <= date('now', 'localtime')
    """).fetchone()[0] or 0

    # 4. LOW STOCK ALERT
    low_stock_count = db.execute("""
        SELECT COUNT(*) FROM stock 
        WHERE quantity <= reorder_level
    """).fetchone()[0] or 0

    # 5. FETCH AI HISTORY
    ai_history = db.execute("""
        SELECT query, response, timestamp 
        FROM ai_queries 
        WHERE user_id = ? 
        ORDER BY id DESC LIMIT 15
    """, (user_id,)).fetchall()

    # Match the HTML list order: [0]=Sales, [1]=Stock, [2]=Suppliers, [3]=Expired
    counters = [f"{sales_today:,}", stock_count, supplier_count, expired_count]

    return render_template('pharmacist_dashboard.html', 
                           name=name, 
                           counters=counters, 
                           low_stock_count=low_stock_count,
                           ai_history=ai_history,
                           current_time=datetime.now())
@app.route('/recent_sales')
@login_required
def recent_sales():
    db = get_db()
    
    raw_sales = db.execute("""
        SELECT s.id, st.name, s.quantity, st.sell_price as price, 
               s.total_price as item_total, s.date, u.username as cashier
        FROM sales s
        JOIN stock st ON s.stock_id = st.id
        JOIN users u ON s.cashier_id = u.id
        ORDER BY s.id DESC
        LIMIT 1
    """).fetchone()

    if not raw_sales:
        return "No sales found to generate invoice."

    invoice_data = {
        "id": raw_sales['id'],
        "cashier": raw_sales['cashier'],
        "date": raw_sales['date'],
        "total": raw_sales['item_total'],
        "products": [  # Changed 'items' to 'products'
            {
                "name": raw_sales['name'],
                "quantity": raw_sales['quantity'],
                "price": raw_sales['price'],
                "total": raw_sales['item_total']
            }
        ]
    }

    return render_template('invoice.html', invoice=invoice_data)

@app.route('/order_history')
@login_required
def order_history():
    # 1. SECURITY Check: Only Admin and Pharmacist should see procurement details
    if session.get('role') not in ['admin', 'pharmacist']:
        flash("Unauthorized access to procurement records.", "danger")
        return redirect(url_for('cashier_dashboard'))

    db = get_db()
    # Fetch all records, most recent first
    orders = db.execute("SELECT * FROM procurement ORDER BY id DESC").fetchall()
    
    # Note: Ensure your file is named 'reorder_list.html' as requested
    return render_template('reorder_list.html', orders=orders)

@app.route('/expiry')
@login_required
def expiry():
    db = get_db()
    
    # IMPROVED SQL: 
    # 1. Calculates days_left accurately using julianday.
    # 2. Filters for anything expired (<= 0) or expiring within 90 days.
    query = """
        SELECT *, 
        CAST(julianday(expiry_date) - julianday('now', 'localtime') AS INTEGER) AS days_left
        FROM stock 
        WHERE (julianday(expiry_date) - julianday('now', 'localtime')) <= 90
        ORDER BY days_left ASC
    """
    
    try:
        expired_items = db.execute(query).fetchall()
        
        # --- AUDIT LOG ---
        # We log the activity for security compliance
        if session.get('role') in ['pharmacist', 'admin']:
            # Ensure log_event is defined in your utilities
            try:
                log_event("Expiry Audit", "Inventory", 
                          details=f"{session.get('role').capitalize()} ({session.get('username')}) reviewed expiry list")
            except NameError:
                print("Note: log_event function not found, skipping log.")

        return render_template('expiry.html', expired_items=expired_items)

    except Exception as e:
        # Detailed error printing for your VSCode terminal
        print(f"CRITICAL: Expiry Calculation Error: {e}")
        flash("System could not calculate shelf life. Check if all dates are in YYYY-MM-DD format.", "danger")
        
        # Safe redirection based on user role
        role = session.get('role')
        if role == 'admin':
            return redirect(url_for('admin_dashboard'))
        elif role == 'pharmacist':
            return redirect(url_for('pharmacist_dashboard'))
        return redirect(url_for('login'))
@app.route('/forgot_password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form.get('email')
        new_pw = request.form.get('password')
        db = get_db()
        if db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone():
            db.execute("UPDATE users SET password=? WHERE email=?", (generate_password_hash(new_pw), email))
            db.commit()
            flash("Password updated successfully!")
            return redirect(url_for('login'))
        flash("Email not found!")
    return render_template('forgot_password.html')

import pandas as pd
from flask import send_file, session, flash, redirect, url_for, render_template
from io import BytesIO

# --- EXISTING VIEW ROUTE ---
@app.route("/audit_logs")
@login_required
def view_audit_logs():
    if session.get('role') != 'admin':
        flash("Access Denied: You do not have permission to view system logs.", "danger")
        return redirect(url_for('admin_dashboard')) 
        
    db = get_db()
    try:
        query = """
            SELECT id, username, action, target_type, details, ip_address,
                   datetime(timestamp) as display_time
            FROM audit_log 
            ORDER BY timestamp DESC 
            LIMIT 100
        """
        logs = db.execute(query).fetchall()
        return render_template("audit_logs.html", logs=logs)
    except Exception as e:
        print(f"Database Error: {e}")
        flash("Could not load logs.", "warning")
        return redirect(url_for('admin_dashboard'))

# --- NEW DOWNLOAD ROUTE ---
@app.route("/download_audit_log")
@login_required
def download_audit_log():
    # Security check
    if session.get('role') != 'admin':
        flash("Unauthorized access.", "danger")
        return redirect(url_for('admin_dashboard'))

    try:
        # 1. Get the database connection
        db = get_db()
        
        # 2. SQL Query to get the logs
        query = """
            SELECT 
                datetime(timestamp) as Time, 
                username as User, 
                action as Action, 
                target_type as Module, 
                details as Details, 
                ip_address as IP_Address 
            FROM audit_log 
            ORDER BY timestamp DESC
        """
        
        # 3. Use the db connection directly (FIXED THIS LINE)
        df = pd.read_sql_query(query, db)

        # 4. Create Excel file in memory
        output = BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='Audit Logs')
        output.seek(0)

        return send_file(
            output, 
            download_name="Pharmacy_Audit_Trail.xlsx", 
            as_attachment=True,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

    except Exception as e:
        print(f"Export Error: {e}")
        flash("Failed to generate Excel report.", "danger")
        return redirect(url_for('view_audit_logs'))
import csv
from io import StringIO
from flask import make_response

@app.route('/download_report')
@login_required
def download_report():
    db = get_db()
    # Fetch sales joined with stock to get medicine names
    sales = db.execute('''
        SELECT s.id, st.name, s.quantity, s.total_price, s.date 
        FROM sales s 
        JOIN stock st ON s.stock_id = st.id
        ORDER BY s.date DESC
    ''').fetchall()

    # Create CSV in memory
    si = StringIO()
    cw = csv.writer(si)
    
    # Header
    cw.writerow(['ID', 'Medicine', 'Quantity', 'Amount (TSH)', 'Date'])

    for sale in sales:
        # Standardizing the date format to YYYY-MM-DD
        # This prevents Excel from showing #####
        clean_date = sale['date'].split(' ')[0] 
        
        cw.writerow([
            sale['id'], 
            sale['name'], 
            sale['quantity'], 
            sale['total_price'], 
            clean_date
        ])

    output = make_response(si.getvalue())
    output.headers["Content-Disposition"] = "attachment; filename=daily_sales_report.csv"
    output.headers["Content-type"] = "text/csv"
    return output
@app.route('/reports')
@login_required
def reports():
    db = get_db()
    
    try:
        # 1. Fetch Inventory Data for Table and Bar Chart
        stock_data = db.execute("SELECT name, quantity, reorder_level FROM stock").fetchall()
        
        stock_items_labels = [row['name'] for row in stock_data]
        stock_items_values = [row['quantity'] for row in stock_data]
        reorder_levels = [row['reorder_level'] for row in stock_data]

        # 2. Fetch Sales Data for the Line Chart (Last 7 Days)
        # Note: We use 'date' here because that is the column name in your database
        sales_query = db.execute("""
            SELECT date as day, SUM(total_price) as daily_revenue 
            FROM sales 
            WHERE date >= date('now', '-7 days')
            GROUP BY day 
            ORDER BY day ASC
        """).fetchall()
        
        sales_dates = [row['day'] for row in sales_query]
        sales_amounts = [row['daily_revenue'] for row in sales_query]

        # Fallback if no sales exist yet to prevent the frontend from crashing
        if not sales_amounts:
            sales_dates = ["No Sales"]
            sales_amounts = [0]

    except Exception as e:
        # This will print the exact error to your terminal if something fails
        print(f"Database Error: {e}")
        stock_items_labels, stock_items_values, reorder_levels = [], [], []
        sales_dates, sales_amounts = ["Error"], [0]

    return render_template('reports.html', 
                           stock_items_labels=stock_items_labels, 
                           stock_items_values=stock_items_values, 
                           reorder_levels=reorder_levels,
                           sales_dates=sales_dates,
                           sales_amounts=sales_amounts)

if __name__ == "__main__":
    app.run(debug=True)