from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from datetime import datetime, timedelta
import threading

import sqlite3
import time
import sys
import json
import os
# ✅ Python 3.12+ SQLite datetime fix
import sqlite3
sqlite3.register_adapter(datetime, lambda d: d.isoformat(" "))
sqlite3.register_adapter(datetime.date, lambda d: d.isoformat())
sqlite3.register_converter("TIMESTAMP", lambda s: datetime.fromisoformat(s.decode()))


# ✅ RESOURCE PATH FUNCTION (for EXE - VERY IMPORTANT)
def resource_path(path):
    try:
        base_path = sys._MEIPASS   # for PyInstaller
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, path)


app = Flask(__name__, template_folder=resource_path("templates"))
config_dir = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "AlfredoughPOS")
config_path = os.path.join(config_dir, "config.json")
with open(config_path, encoding="utf-8") as config_file:
    local_config = json.load(config_file)
app.secret_key = local_config["secret_key"]


# ✅ DATABASE PATH - User ke Documents folder mein save hoga
DB_FOLDER = os.path.join(os.path.expanduser("~"), "Documents", "AlfredoughPOS")
os.makedirs(DB_FOLDER, exist_ok=True)
DB_PATH = os.path.join(DB_FOLDER, "database.db")


# ✅ SQLite Connection Function
def create_connection():
    conn = sqlite3.connect(DB_PATH, 
        detect_types=sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES)
    conn.row_factory = sqlite3.Row   # dictionary jaisa access milega
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


# ✅ DATABASE SETUP - Pehli baar tables banao
def setup_database():
    conn = create_connection()
    cursor = conn.cursor()

    cursor.executescript("""
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT,
            password TEXT
        );

        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT,
            address TEXT,
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            price REAL,
            status TEXT DEFAULT 'active',
            category_id INTEGER,
            FOREIGN KEY (category_id) REFERENCES categories(id)
        );

        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            total_amount REAL,
            order_type TEXT,
            extra_info TEXT,
            status TEXT NOT NULL DEFAULT 'completed',
            refunded_amount REAL NOT NULL DEFAULT 0,
            original_total REAL DEFAULT 0,
            discount_percent REAL DEFAULT 0,
            discount_amount REAL DEFAULT 0,
            service_percent REAL DEFAULT 0,
            service_amount REAL DEFAULT 0,
            delivery_amount REAL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS product_variants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER,
            variant_name TEXT,
            status TEXT DEFAULT 'active',
            price REAL,
            FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER,
            product_id INTEGER,
            variant_id INTEGER,
            quantity INTEGER DEFAULT 1,
            FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
            FOREIGN KEY (product_id) REFERENCES products(id),
            FOREIGN KEY (variant_id) REFERENCES product_variants(id)
        );

        CREATE TABLE IF NOT EXISTS kitchen_stock (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            quantity REAL,
            unit TEXT
        );

        CREATE TABLE IF NOT EXISTS kitchen_stock_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            stock_id INTEGER,
            stock_name TEXT,
            action TEXT NOT NULL,
            quantity REAL,
            unit TEXT,
            note TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS order_edits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            edited_order_id INTEGER,
            admin_id INTEGER,
            change_details TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (order_id) REFERENCES orders(id),
            FOREIGN KEY (edited_order_id) REFERENCES orders(id),
            FOREIGN KEY (admin_id) REFERENCES admins(id)
        );

        CREATE TABLE IF NOT EXISTS order_cancellations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            admin_id INTEGER,
            reason TEXT,
            cancelled_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (order_id) REFERENCES orders(id),
            FOREIGN KEY (admin_id) REFERENCES admins(id)
        );

        CREATE TABLE IF NOT EXISTS order_returns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            admin_id INTEGER,
            reason TEXT,
            refund_amount REAL,
            returned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (order_id) REFERENCES orders(id),
            FOREIGN KEY (admin_id) REFERENCES admins(id)
        );

        CREATE TABLE IF NOT EXISTS service_settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            service_percent REAL DEFAULT 0
        );
    """)

    # Default admin insert karo agar already nahi hai
    cursor.execute("SELECT COUNT(*) FROM admins")
    if cursor.fetchone()[0] == 0:
        cursor.execute("INSERT INTO admins (username, password) VALUES (?, ?)", (local_config["admin_username"], local_config["admin_password"]))

    # Default service setting
    cursor.execute("SELECT COUNT(*) FROM service_settings")
    if cursor.fetchone()[0] == 0:
        cursor.execute("INSERT INTO service_settings (service_percent) VALUES (?)", (0,))

    conn.commit()
    conn.close()
    print("[SUCCESS] Database ready!")


# Database setup chalao app start hone pe
with app.app_context():
    setup_database()


# ✅ Dual DB config (sirf compatibility ke liye rakha hai - ab sirf ek DB hai)
app.config['SECONDARY_DB_ACTIVE'] = False
app.config['CURRENT_DISPLAY_DB'] = 'pos1'


# ✅ Toggle route - ab kuch nahi karta sirf flash deta hai
@app.route('/toggle_secondary_db')
def toggle_secondary_db():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))
    flash('ℹ️ Single database mode - Secondary DB not available in this version.')
    return redirect(url_for('dashboard'))


# ✅ Sync routes - ab sirf message dete hain
@app.route('/sync_databases')
def sync_databases():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))
    flash('ℹ️ Single database mode - Sync not required.')
    return redirect(url_for('dashboard'))


@app.route('/sync_order_mapping')
def sync_order_mapping():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))
    flash('ℹ️ Single database mode - Sync not required.')
    return redirect(url_for('dashboard'))


# ✅ Save order to database
def save_order_to_all_databases(order_data):
    conn = create_connection()
    cursor = conn.cursor()

    print(f"💾 SAVING: service_percent={order_data.get('service_percent')}, service_amount={order_data.get('service_amount')}, delivery_amount={order_data.get('delivery_amount')}")

    cursor.execute("""
        INSERT INTO orders (total_amount, order_type, extra_info,
                           original_total, discount_percent, discount_amount,
                           service_percent, service_amount, delivery_amount)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        order_data['final_total'],
        order_data['type'],
        order_data['info'],
        order_data['original_total'],
        order_data['discount_percent'],
        order_data['discount_amount'],
        order_data['service_percent'],
        order_data['service_amount'],
        order_data['delivery_amount']  # ✅ Make sure this is included
    ))
    order_id = cursor.lastrowid

    for item in order_data['items']:
        cursor.execute(
            "INSERT INTO order_items (order_id, product_id, variant_id, quantity) VALUES (?, ?, ?, ?)",
            (order_id, item['product_id'], item['variant_id'], item['quantity'])
        )

    conn.commit()
    conn.close()
    return {'pos1': order_id, 'pos2': None}


# ✅ Update order status
def update_order_status_in_both_dbs(order_id, status, refund_amount=None, reason="", action_type="cancel"):
    results = {'pos1': False, 'pos2': False}

    try:
        conn = create_connection()
        cursor = conn.cursor()
        admin_id = session.get('admin')

        if status == 'cancelled':
            cursor.execute(
                "UPDATE orders SET status='cancelled', refunded_amount=total_amount WHERE id=?",
                (order_id,)
            )
            cursor.execute(
                "INSERT INTO order_cancellations (order_id, admin_id, reason) VALUES (?, ?, ?)",
                (order_id, admin_id, reason)
            )

        elif status == 'returned':
            cursor.execute(
                "UPDATE orders SET status='returned', refunded_amount=? WHERE id=?",
                (refund_amount, order_id)
            )
            cursor.execute(
                "INSERT INTO order_returns (order_id, admin_id, reason, refund_amount) VALUES (?, ?, ?, ?)",
                (order_id, admin_id, reason, refund_amount)
            )

        conn.commit()
        conn.close()
        results['pos1'] = True
        print(f"✅ Updated order #{order_id} to {status}")

    except Exception as e:
        print(f"❌ Error updating order: {str(e)}")
        flash(f"Warning: Could not update database: {str(e)}")

    return results


# ✅ HOME
@app.route('/')
def home():
    return render_template('index.html')


# ✅ ADMIN LOGIN
@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        conn = create_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM admins WHERE username=? AND password=?", (username, password))
        admin = cursor.fetchone()
        conn.close()

        if admin:
            session['admin'] = admin['id']
            return redirect(url_for('dashboard'))
        else:
            flash("Invalid login")
            return redirect(url_for('admin_login'))

    return render_template('admin_login.html')


# ✅ DASHBOARD
@app.route('/dashboard')
def dashboard():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    # Session db_mode set karo (compatibility ke liye)
    if 'db_mode' not in session:
        session['db_mode'] = 'pos1'
    app.config['CURRENT_DISPLAY_DB'] = 'pos1'
    app.config['SECONDARY_DB_ACTIVE'] = False

    conn = create_connection()
    cursor = conn.cursor()

    today = datetime.today().replace(hour=0, minute=0, second=0, microsecond=0)
    start_of_week = today - timedelta(days=today.weekday())
    start_of_month = today.replace(day=1)

    def get_stats(start_date):
        cursor.execute("""
            SELECT COUNT(*), COALESCE(SUM(total_amount - COALESCE(refunded_amount, 0)), 0)
            FROM orders
            WHERE created_at >= ?
            AND status NOT IN ('cancelled')
        """, (start_date,))
        row = cursor.fetchone()
        count = row[0] if row[0] else 0
        total = row[1] if row[1] else 0
        return {'orders': count, 'total': total}

    stats = {
        'today': get_stats(today),
        'week': get_stats(start_of_week),
        'month': get_stats(start_of_month)
    }

    conn.close()
    return render_template('dashboard.html', stats=stats)


# ✅ ADD PRODUCT
@app.route('/add_product', methods=['GET', 'POST'])
def add_product():
    conn = create_connection()
    cursor = conn.cursor()

    if request.method == 'POST':
        name = request.form['name']
        new_category = request.form.get('new_category', '').strip()
        category_id = request.form.get('category_id')

        if new_category:
            cursor.execute("INSERT INTO categories (name) VALUES (?)", (new_category,))
            conn.commit()
            category_id = cursor.lastrowid
        else:
            category_id = int(category_id)

        cursor.execute("INSERT INTO products (name, price, category_id) VALUES (?, ?, ?)", (name, 0, category_id))
        product_id = cursor.lastrowid

        variant_names = request.form.getlist('variant_name[]')
        variant_prices = request.form.getlist('price[]')

        for vname, vprice in zip(variant_names, variant_prices):
            cursor.execute(
                "INSERT INTO product_variants (product_id, variant_name, price) VALUES (?, ?, ?)",
                (product_id, vname, vprice)
            )

        conn.commit()
        conn.close()
        flash('Product with variants added successfully.')
        return redirect(url_for('view_products'))

    cursor.execute("SELECT id, name FROM categories")
    categories = cursor.fetchall()
    conn.close()
    return render_template('add_product.html', categories=categories)


# ✅ VIEW PRODUCTS
@app.route('/view_products')
def view_products():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    conn = create_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT c.name AS category_name, p.id AS product_id, p.name AS product_name,
               v.id AS variant_id, v.variant_name, v.price
        FROM categories c
        JOIN products p ON c.id = p.category_id
        LEFT JOIN product_variants v ON p.id = v.product_id
        WHERE p.status = 'active'
        ORDER BY c.name, p.name, v.variant_name
    """)
    rows = cursor.fetchall()
    conn.close()

    category_products = {}
    for row in rows:
        cat_name = row['category_name']
        pid = row['product_id']
        pname = row['product_name']
        vid = row['variant_id']
        vname = row['variant_name']
        price = row['price']

        if cat_name not in category_products:
            category_products[cat_name] = {}
        if pid not in category_products[cat_name]:
            category_products[cat_name][pid] = {'name': pname, 'variants': []}
        if vid:
            category_products[cat_name][pid]['variants'].append({
                'id': vid, 'variant_name': vname, 'price': price
            })

    return render_template('view_products.html', category_products=category_products)


# ✅ CREATE ORDER
@app.route('/create_order', methods=['GET', 'POST'])
def create_order():
    conn = create_connection()
    cursor = conn.cursor()

    if request.method == 'POST':
        variant_ids = request.form.getlist('variant')
        quantities = request.form.getlist('quantity')
        order_type = request.form['order_type']
        extra_info = request.form.get('extra_info', '')

        discount_percent = float(request.form.get('discount_percent', 0))
        service_percent = float(request.form.get('service_percent', 0))
        delivery_amount = float(request.form.get('delivery_amount', 0))

        # Debug print
        print(f"🔍 Creating Order: Type={order_type}, Discount={discount_percent}%, Service={service_percent}%, Delivery=Rs.{delivery_amount}")

        original_total = 0.0
        for i, variant_id in enumerate(variant_ids):
            cursor.execute("SELECT price FROM product_variants WHERE id=? AND status='active'", (variant_id,))
            variant = cursor.fetchone()
            if variant:
                price = float(variant['price'])
                quantity = int(quantities[i])
                original_total += price * quantity

        final_total = original_total
        discount_amount = 0.0
        if discount_percent > 0:
            discount_amount = (original_total * discount_percent) / 100.0
            final_total = original_total - discount_amount

        service_amount = 0.0
        if service_percent > 0 and order_type == 'dinning':
            service_amount = (final_total * service_percent) / 100.0
            final_total = final_total + service_amount

        # ✅ FIX: For Delivery orders, ADD delivery amount AFTER discount and service
        if order_type == 'Delivery':
            final_total = final_total + delivery_amount
            print(f"🚚 Delivery order: Added Rs.{delivery_amount}, New total: Rs.{final_total}")

        order_data = {
            'final_total': final_total,
            'original_total': original_total,
            'discount_percent': discount_percent,
            'discount_amount': discount_amount,
            'service_percent': service_percent,
            'service_amount': service_amount,
            'delivery_amount': delivery_amount,  # ✅ Make sure this is included
            'type': order_type,
            'info': extra_info,
            'items': []
        }

        for i, variant_id in enumerate(variant_ids):
            quantity = int(quantities[i])
            cursor.execute("SELECT product_id FROM product_variants WHERE id=? AND status='active'", (variant_id,))
            variant = cursor.fetchone()
            if variant:
                order_data['items'].append({
                    'product_id': variant['product_id'],
                    'variant_id': variant_id,
                    'quantity': quantity
                })

        conn.close()
        
        print(f"💾 Saving order with delivery_amount={delivery_amount}")
        result = save_order_to_all_databases(order_data)
        pos1_order_id = result['pos1']

        if pos1_order_id:
            # ✅ Redirect with ALL parameters including delivery
            return redirect(url_for('view_invoice', 
                                    order_id=pos1_order_id,
                                    discount_percent=discount_percent,
                                    discount_amount=discount_amount,
                                    service_percent=service_percent,
                                    service_amount=service_amount,
                                    delivery_amount=delivery_amount,
                                    original_total=original_total))
        else:
            flash("❌ Error: Order could not be created")
            return redirect(url_for('create_order'))

    # GET - show products (keep your existing GET code)
    cursor.execute("""
        SELECT pv.id, pv.product_id, pv.variant_name, pv.price,
               p.name as product_name, c.name as category_name
        FROM product_variants pv
        JOIN products p ON pv.product_id = p.id
        JOIN categories c ON p.category_id = c.id
        WHERE pv.status='active' AND p.status='active'
        ORDER BY c.name, p.name, pv.variant_name
    """)
    variants = cursor.fetchall()
    conn.close()

    grouped = {}
    for variant in variants:
        category = variant['category_name']
        if category not in grouped:
            grouped[category] = []
        if variant['variant_name'] and variant['variant_name'].lower() != 'regular':
            label = f"{variant['product_name']} - {variant['variant_name']}"
        else:
            label = variant['product_name']
        grouped[category].append({
            'variant_id': variant['id'],
            'label': label,
            'price': variant['price']
        })

    return render_template('create_order.html', grouped=grouped)


# ✅ VIEW INVOICE
@app.route("/invoice/<int:order_id>")
def view_invoice(order_id):
    try:
        conn = create_connection()
        cur = conn.cursor()

        cur.execute("""
            SELECT id, total_amount, created_at, order_type, extra_info,
                   status, refunded_amount, original_total,
                   discount_percent, discount_amount,
                   service_percent, service_amount, delivery_amount
            FROM orders WHERE id=?
        """, (order_id,))
        order = cur.fetchone()

        if not order:
            conn.close()
            return "Order not found", 404

        cur.execute("""
            SELECT p.name, v.variant_name, v.price, oi.quantity
            FROM order_items oi
            LEFT JOIN product_variants v ON oi.variant_id = v.id
            LEFT JOIN products p ON oi.product_id = p.id
            WHERE oi.order_id=?
        """, (order_id,))
        items = cur.fetchall()

        # Edit mapping check
        cur.execute("SELECT order_id FROM order_edits WHERE edited_order_id=?", (order_id,))
        r = cur.fetchone()
        original_order_id = r['order_id'] if r else None

        cur.execute("SELECT edited_order_id FROM order_edits WHERE order_id=?", (order_id,))
        r2 = cur.fetchone()
        replaced_by_order_id = r2['edited_order_id'] if r2 else None

        conn.close()

        # CRITICAL FIX: Convert all values properly
        order_id_val = order['id']
        final_total = float(order['total_amount']) if order['total_amount'] is not None else 0
        created_at = order['created_at']
        order_type = order['order_type']
        extra_info = order['extra_info']
        status = order['status']
        refunded = float(order['refunded_amount']) if order['refunded_amount'] is not None else 0
        original_total = float(order['original_total']) if order['original_total'] is not None else final_total
        
        # FIX: Handle NULL values properly
        disc_pct = float(order['discount_percent']) if order['discount_percent'] is not None else 0
        disc_amt = float(order['discount_amount']) if order['discount_amount'] is not None else 0
        svc_pct = float(order['service_percent']) if order['service_percent'] is not None else 0
        svc_amt = float(order['service_amount']) if order['service_amount'] is not None else 0
        del_amt = float(order['delivery_amount']) if order['delivery_amount'] is not None else 0

        # Debug print - check your console!
        print(f"📊 INVOICE #{order_id}: Service={svc_pct}% (${svc_amt}), Delivery=${del_amt}, Discount={disc_pct}%")

        # created_at ko datetime mein convert
        if isinstance(created_at, str):
            try:
                created_at = datetime.strptime(created_at, '%Y-%m-%d %H:%M:%S')
            except:
                created_at = datetime.strptime(created_at, '%Y-%m-%d %H:%M:%S.%f')

        is_admin = 'admin' in session

        # Staff name
        staff_name = None
        if is_admin:
            conn2 = create_connection()
            c2 = conn2.cursor()
            c2.execute("SELECT username FROM admins WHERE id=?", (session.get('admin'),))
            adm = c2.fetchone()
            staff_name = adm['username'].upper() if adm else None
            conn2.close()

        return render_template("invoice.html",
                               order=(order_id_val, final_total, created_at, order_type, extra_info, status, refunded),
                               items=items,
                               is_admin=is_admin,
                               original_total=original_total,
                               discount_percent=disc_pct,
                               discount_amount=disc_amt,
                               service_percent=svc_pct,
                               service_amount=svc_amt,
                               delivery_amount=del_amt,
                               original_order_id=original_order_id,
                               replaced_by_order_id=replaced_by_order_id,
                               staff_name=staff_name,
                               db_info=f"SQLite - Order #{order_id}")

    except Exception as e:
        print(f"❌ Invoice error: {str(e)}")
        return f"Error: {str(e)}", 500


# ✅ GENERATE INVOICE PAGE
@app.route("/generate_invoice")
def generate_invoice():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))
    return render_template("generate_invoice.html")


# ✅ VIEW INVOICES
@app.route("/view_invoices/<string:range_type>")
def view_invoices(range_type):
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    conn = create_connection()
    cur = conn.cursor()

    today = datetime.today()
    if range_type == 'today':
        start = today.replace(hour=0, minute=0, second=0, microsecond=0)
    elif range_type == 'week':
        start = today - timedelta(days=today.weekday())
        start = start.replace(hour=0, minute=0, second=0, microsecond=0)
    elif range_type == 'month':
        start = today.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        flash("Invalid range type")
        return redirect(url_for('generate_invoice'))

    cur.execute("""
        SELECT id, total_amount, order_type, status, refunded_amount, created_at
        FROM orders
        WHERE created_at >= ?
        ORDER BY created_at DESC
    """, (start,))
    rows = cur.fetchall()
    conn.close()

    # Row factory se objects banao jo template mein kaam karein
    invoices = []
    for row in rows:
        created_at = row['created_at']
        if isinstance(created_at, str):
            try:
                created_at = datetime.strptime(created_at, '%Y-%m-%d %H:%M:%S')
            except:
                try:
                    created_at = datetime.strptime(created_at, '%Y-%m-%d %H:%M:%S.%f')
                except:
                    pass
        invoices.append({
            'id': row['id'],
            'total_amount': row['total_amount'],
            'order_type': row['order_type'],
            'status': row['status'],
            'refunded_amount': row['refunded_amount'],
            'created_at': created_at
        })

    return render_template("view_invoices.html", invoices=invoices, range_type=range_type)


# ✅ PUBLIC INVOICES
@app.route("/public_invoices/<string:range_type>")
def public_invoices(range_type):
    conn = create_connection()
    cur = conn.cursor()

    today = datetime.today()
    if range_type == 'today':
        start = today.replace(hour=0, minute=0, second=0, microsecond=0)
    elif range_type == 'week':
        start = today - timedelta(days=today.weekday())
        start = start.replace(hour=0, minute=0, second=0, microsecond=0)
    elif range_type == 'month':
        start = today.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        flash("Invalid range type")
        return redirect(url_for('home'))

    cur.execute("""
        SELECT id, total_amount, order_type, status, created_at
        FROM orders
        WHERE created_at >= ?
        ORDER BY created_at DESC
    """, (start,))
    rows = cur.fetchall()
    conn.close()

    invoices = []
    for row in rows:
        created_at = row['created_at']
        if isinstance(created_at, str):
            try:
                created_at = datetime.strptime(created_at, '%Y-%m-%d %H:%M:%S')
            except:
                try:
                    created_at = datetime.strptime(created_at, '%Y-%m-%d %H:%M:%S.%f')
                except:
                    pass
        invoices.append({
            'id': row['id'],
            'total_amount': row['total_amount'],
            'order_type': row['order_type'],
            'status': row['status'],
            'created_at': created_at
        })

    print(f"Found {len(invoices)} invoices for {range_type}")
    return render_template("public_invoices.html", invoices=invoices, range_type=range_type)


# ✅ SEARCH INVOICE
@app.route("/search_invoice", methods=["GET"])
def search_invoice():
    invoice_id = request.args.get('invoice_id')

    if not invoice_id:
        flash("Please enter an invoice ID")
        return redirect(url_for('public_invoices', range_type='today'))

    conn = create_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM orders WHERE id=?", (invoice_id,))
    invoice = cur.fetchone()
    conn.close()

    if invoice:
        return redirect(url_for('view_invoice', order_id=invoice_id))
    else:
        flash(f"Invoice #{invoice_id} not found")
        return redirect(url_for('public_invoices', range_type='today'))


# ✅ DELETE PRODUCT
@app.route('/delete_product/<int:product_id>', methods=['POST'])
def delete_product(product_id):
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    conn = create_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE products SET status='inactive' WHERE id=?", (product_id,))
    cursor.execute("UPDATE product_variants SET status='inactive' WHERE product_id=?", (product_id,))
    conn.commit()
    conn.close()
    flash("Product deleted successfully.")
    return redirect(url_for('view_products'))


# ✅ MANAGE ORDER
@app.route("/manage_order/<int:order_id>")
def manage_order(order_id):
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    conn = create_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT id, total_amount, order_type, status, refunded_amount, created_at
        FROM orders WHERE id=?
    """, (order_id,))
    order = cur.fetchone()

    if not order:
        conn.close()
        return "Order not found", 404

    cur.execute("""
        SELECT oi.id, p.name, pv.variant_name, oi.quantity, p.price, pv.price
        FROM order_items oi
        LEFT JOIN products p ON oi.product_id = p.id
        LEFT JOIN product_variants pv ON oi.variant_id = pv.id
        WHERE oi.order_id=?
    """, (order_id,))
    items = cur.fetchall()

    cur.execute("SELECT edited_order_id FROM order_edits WHERE order_id=?", (order_id,))
    r = cur.fetchone()
    edited_order_id = r['edited_order_id'] if r else None

    cur.execute("SELECT order_id FROM order_edits WHERE edited_order_id=?", (order_id,))
    r2 = cur.fetchone()
    original_order_id = r2['order_id'] if r2 else None

    conn.close()

    return render_template("manage_order.html",
                           order=order,
                           items=items,
                           edited_order_id=edited_order_id,
                           original_order_id=original_order_id)


# ✅ CANCEL ORDER
@app.route("/cancel_order/<int:order_id>", methods=["POST"])
def cancel_order(order_id):
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    reason = request.form.get('reason', 'Cancelled by admin')
    results = update_order_status_in_both_dbs(order_id=order_id, status='cancelled', reason=reason)

    if results['pos1']:
        flash("✅ Order cancelled successfully.")
    else:
        flash("❌ Failed to cancel order!")

    return redirect(url_for("manage_order", order_id=order_id))


# ✅ RETURN ORDER
@app.route("/return_order/<int:order_id>", methods=["POST"])
def return_order(order_id):
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    conn = create_connection()
    cur = conn.cursor()
    cur.execute("SELECT total_amount FROM orders WHERE id=?", (order_id,))
    order = cur.fetchone()
    conn.close()

    if not order:
        flash("Order not found")
        return redirect(url_for('manage_order', order_id=order_id))

    total_amount = order['total_amount']
    reason = request.form.get('reason', 'Customer Return')

    results = update_order_status_in_both_dbs(
        order_id=order_id, status='returned',
        refund_amount=total_amount, reason=reason
    )

    if results['pos1']:
        flash("✅ Order returned successfully.")
    else:
        flash("❌ Failed to return order!")

    return redirect(url_for("manage_order", order_id=order_id))


# ✅ EDIT ORDER
@app.route("/edit_order/<int:order_id>", methods=["GET", "POST"])
def edit_order(order_id):
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    if request.method == "GET":
        conn = create_connection()
        cur = conn.cursor()

        cur.execute("SELECT id, total_amount, order_type, extra_info FROM orders WHERE id=?", (order_id,))
        order = cur.fetchone()

        if not order:
            conn.close()
            flash("Order not found")
            return redirect(url_for('generate_invoice'))

        cur.execute("""
            SELECT oi.id, p.name, pv.variant_name, pv.id as variant_id, oi.quantity, pv.price
            FROM order_items oi
            LEFT JOIN products p ON oi.product_id = p.id
            LEFT JOIN product_variants pv ON oi.variant_id = pv.id
            WHERE oi.order_id=?
        """, (order_id,))
        items = cur.fetchall()

        cur.execute("""
            SELECT c.name AS category, v.id AS variant_id,
                   (p.name || ' - ' || v.variant_name) AS label, v.price
            FROM product_variants v
            JOIN products p ON v.product_id = p.id
            JOIN categories c ON p.category_id = c.id
            WHERE p.status='active' AND v.status='active'
            ORDER BY c.name
        """)
        variants = cur.fetchall()
        conn.close()

        grouped = {}
        for item in variants:
            category = item['category']
            if category not in grouped:
                grouped[category] = []
            grouped[category].append({
                'variant_id': item['variant_id'],
                'label': item['label'],
                'price': item['price']
            })

        return render_template("edit_order.html", order=order, items=items, grouped=grouped)

    # POST
    conn = create_connection()
    cur = conn.cursor()

    try:
        variant_ids = request.form.getlist('variant[]')
        quantities = request.form.getlist('quantity[]')
        new_variant_ids = request.form.getlist('new_variant[]')
        new_quantities = request.form.getlist('new_quantity[]')
        order_type = request.form['order_type']
        extra_info = request.form.get('extra_info', '')

        all_variant_ids = variant_ids + new_variant_ids
        all_quantities = quantities + new_quantities

        total_amount = 0
        items_data = []

        for i, variant_id in enumerate(all_variant_ids):
            if variant_id and all_quantities[i] and str(all_quantities[i]).strip():
                quantity = int(all_quantities[i])
                cur.execute("SELECT product_id, price FROM product_variants WHERE id=?", (variant_id,))
                variant = cur.fetchone()
                if variant:
                    price = float(variant['price'])
                    total_amount += price * quantity
                    items_data.append({
                        'product_id': variant['product_id'],
                        'variant_id': int(variant_id),
                        'quantity': quantity,
                        'price': price
                    })

        if not items_data:
            flash("Cannot create order with no items")
            conn.close()
            return redirect(url_for('edit_order', order_id=order_id))

        # New order insert karo
        cur.execute("""
            INSERT INTO orders (total_amount, order_type, extra_info, status)
            VALUES (?, ?, ?, 'edited')
        """, (total_amount, order_type, extra_info))
        new_order_id = cur.lastrowid

        for item in items_data:
            cur.execute("""
                INSERT INTO order_items (order_id, product_id, variant_id, quantity)
                VALUES (?, ?, ?, ?)
            """, (new_order_id, item['product_id'], item['variant_id'], item['quantity']))

        # Original order cancel karo
        cur.execute("""
            UPDATE orders SET status='cancelled', refunded_amount=total_amount WHERE id=?
        """, (order_id,))

        # Log cancellation
        admin_id = session.get('admin')
        cur.execute("""
            INSERT INTO order_cancellations (order_id, admin_id, reason)
            VALUES (?, ?, ?)
        """, (order_id, admin_id, f"Auto-cancelled due to edit. Replaced by order #{new_order_id}"))

        # Log edit
        change_details = f"Edited order #{order_id}: items modified, new total Rs. {total_amount}"
        cur.execute("""
            INSERT INTO order_edits (order_id, edited_order_id, admin_id, change_details)
            VALUES (?, ?, ?, ?)
        """, (order_id, new_order_id, admin_id, change_details))

        conn.commit()
        conn.close()

        flash("✅ Order edited successfully! Original order cancelled.")
        return redirect(url_for('view_invoice', order_id=new_order_id))

    except Exception as e:
        conn.rollback()
        conn.close()
        flash(f"Error editing order: {str(e)}")
        print(f"Edit order error: {str(e)}")
        return redirect(url_for('edit_order', order_id=order_id))


# ✅ EDITED INVOICES
@app.route("/edited_invoices")
def edited_invoices():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    conn = create_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT e.edited_order_id, o.total_amount, o.order_type, o.created_at,
               e.change_details, e.created_at as edit_date
        FROM order_edits e
        JOIN orders o ON e.edited_order_id = o.id
        ORDER BY e.created_at DESC
    """)
    rows = cur.fetchall()
    conn.close()

    result = []
    for row in rows:
        edit_date = row['edit_date']
        if isinstance(edit_date, str):
            try:
                edit_date = datetime.strptime(edit_date, '%Y-%m-%d %H:%M:%S')
            except:
                pass
        result.append((
            row['edited_order_id'],
            row['total_amount'],
            row['order_type'],
            row['created_at'],
            row['change_details'],
            edit_date
        ))

    return render_template("edited_invoices.html", rows=result)


# ✅ ORDER HISTORY
@app.route("/order_history")
def order_history():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    conn = create_connection()
    cur = conn.cursor()

    # SQLite mein UNION ke saath comments nahi hote
    cur.execute("""
        SELECT e.edited_order_id as order_id, o.total_amount, o.order_type, o.status,
               o.created_at, e.change_details as details, e.created_at as action_date,
               'edit' as action_type
        FROM order_edits e
        JOIN orders o ON e.edited_order_id = o.id
        UNION ALL
        SELECT c.order_id, o.total_amount, o.order_type, o.status,
               o.created_at, c.reason as details, c.cancelled_at as action_date,
               'cancel' as action_type
        FROM order_cancellations c
        JOIN orders o ON c.order_id = o.id
        UNION ALL
        SELECT r.order_id, o.total_amount, o.order_type, o.status,
               o.created_at, ('Refund: Rs. ' || r.refund_amount || ' - ' || r.reason) as details,
               r.returned_at as action_date, 'return' as action_type
        FROM order_returns r
        JOIN orders o ON r.order_id = o.id
        ORDER BY action_date DESC
    """)

    rows = cur.fetchall()
    conn.close()

    history = []
    for row in rows:
        action_date = row['action_date']
        if isinstance(action_date, str):
            try:
                action_date = datetime.strptime(action_date, '%Y-%m-%d %H:%M:%S')
            except:
                pass
        history.append((
            row['order_id'], row['total_amount'], row['order_type'],
            row['status'], row['created_at'], row['details'],
            action_date, row['action_type']
        ))

    return render_template("order_history.html", history=history)


# ✅ CUSTOMERS
@app.route('/customers')
def customers():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    conn = create_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM customers ORDER BY name")
    rows = cursor.fetchall()
    conn.close()

    customers_list = []
    for row in rows:
        created_at = row['created_at']
        if isinstance(created_at, str):
            try:
                created_at = datetime.strptime(created_at, '%Y-%m-%d %H:%M:%S')
            except:
                pass
        customers_list.append({
            'id': row['id'],
            'name': row['name'],
            'phone': row['phone'],
            'address': row['address'],
            'notes': row['notes'],
            'created_at': created_at
        })

    return render_template('customers.html', customers=customers_list)


# ✅ ADD CUSTOMER
@app.route('/add_customer', methods=['POST'])
def add_customer():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    name = request.form['name']
    phone = request.form.get('phone', '')
    address = request.form.get('address', '')
    notes = request.form.get('notes', '')

    conn = create_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO customers (name, phone, address, notes)
        VALUES (?, ?, ?, ?)
    """, (name, phone, address, notes))
    conn.commit()
    conn.close()

    flash(f"✅ Customer '{name}' added successfully!")
    return redirect(url_for('customers'))


# ✅ SEARCH CUSTOMERS
@app.route('/search_customers')
def search_customers():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    query = request.args.get('q', '')
    conn = create_connection()
    cursor = conn.cursor()

    if query:
        cursor.execute("""
            SELECT * FROM customers
            WHERE name LIKE ? OR phone LIKE ? OR address LIKE ?
            ORDER BY name LIMIT 10
        """, (f'%{query}%', f'%{query}%', f'%{query}%'))
    else:
        cursor.execute("SELECT * FROM customers ORDER BY name LIMIT 10")

    rows = cursor.fetchall()
    conn.close()

    customers = [dict(row) for row in rows]
    return jsonify({'customers': customers})


# ✅ KITCHEN STOCK
@app.route('/kitchen_stock', methods=['GET', 'POST'])
def kitchen_stock():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    conn = create_connection()
    cursor = conn.cursor()

    if request.method == 'POST':
        name = request.form['item_name'].strip()
        try:
            quantity = float(request.form['quantity'])
        except:
            flash("Invalid quantity")
            conn.close()
            return redirect(url_for('kitchen_stock'))
        unit = request.form['unit'].strip()

        cursor.execute("INSERT INTO kitchen_stock (name, quantity, unit) VALUES (?, ?, ?)",
                       (name, quantity, unit))
        stock_id = cursor.lastrowid
        conn.commit()

        cursor.execute(
            "INSERT INTO kitchen_stock_history (stock_id, stock_name, action, quantity, unit, note) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (stock_id, name, 'add', quantity, unit, f"Added {quantity} {unit} of {name}")
        )
        conn.commit()

        flash(f"{name} ({quantity} {unit}) added to kitchen stock.")
        conn.close()
        return redirect(url_for('kitchen_stock'))

    cursor.execute("SELECT id, name, quantity, unit FROM kitchen_stock")
    stock_items = cursor.fetchall()
    conn.close()
    return render_template('kitchen_stock.html', stock_items=stock_items)


# ✅ UPDATE STOCK
@app.route('/update_stock/<int:stock_id>', methods=['POST'])
def update_stock(stock_id):
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    try:
        delta = float(request.form['quantity'])
    except:
        flash("Invalid quantity")
        return redirect(url_for('kitchen_stock'))

    if delta == 0:
        flash("Quantity is zero, nothing changed.")
        return redirect(url_for('kitchen_stock'))

    conn = create_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT name, unit FROM kitchen_stock WHERE id=?", (stock_id,))
    row = cursor.fetchone()
    if not row:
        flash("Stock item not found.")
        conn.close()
        return redirect(url_for('kitchen_stock'))

    name, unit = row['name'], row['unit']
    cursor.execute("UPDATE kitchen_stock SET quantity = quantity + ? WHERE id=?", (delta, stock_id))
    cursor.execute(
        "INSERT INTO kitchen_stock_history (stock_id, stock_name, action, quantity, unit, note) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (stock_id, name, 'update', delta, unit,
         f"Increased {name} by {delta} {unit}" if delta > 0 else f"Decreased {name} by {abs(delta)} {unit}")
    )
    conn.commit()
    conn.close()
    flash('Stock updated successfully.')
    return redirect(url_for('kitchen_stock'))


# ✅ USE STOCK
@app.route('/use_stock/<int:stock_id>', methods=['POST'])
def use_stock(stock_id):
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    try:
        used_qty = float(request.form['used_quantity'])
    except:
        flash("Invalid used quantity")
        return redirect(url_for('kitchen_stock'))

    if used_qty <= 0:
        flash("Used quantity must be greater than zero.")
        return redirect(url_for('kitchen_stock'))

    conn = create_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT name, quantity, unit FROM kitchen_stock WHERE id=?", (stock_id,))
    row = cursor.fetchone()
    if not row:
        flash("Stock item not found.")
        conn.close()
        return redirect(url_for('kitchen_stock'))

    name, current_qty, unit = row['name'], row['quantity'], row['unit']

    if current_qty < used_qty:
        flash(f"Not enough stock. Available: {current_qty} {unit}")
        conn.close()
        return redirect(url_for('kitchen_stock'))

    cursor.execute("UPDATE kitchen_stock SET quantity = quantity - ? WHERE id=?", (used_qty, stock_id))
    cursor.execute(
        "INSERT INTO kitchen_stock_history (stock_id, stock_name, action, quantity, unit, note) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (stock_id, name, 'use', used_qty, unit, f"Used {used_qty} {unit} of {name}")
    )
    conn.commit()
    conn.close()
    flash('Stock usage recorded.')
    return redirect(url_for('kitchen_stock'))


# ✅ DELETE STOCK
@app.route('/delete_stock/<int:stock_id>', methods=['POST'])
def delete_stock(stock_id):
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    conn = create_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT name, quantity, unit FROM kitchen_stock WHERE id=?", (stock_id,))
    row = cursor.fetchone()
    if not row:
        flash("Stock item not found.")
        conn.close()
        return redirect(url_for('kitchen_stock'))

    name, qty, unit = row['name'], row['quantity'], row['unit']

    cursor.execute(
        "INSERT INTO kitchen_stock_history (stock_id, stock_name, action, quantity, unit, note) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (stock_id, name, 'delete', qty, unit, f"Deleted {qty} {unit} of {name}")
    )
    cursor.execute("DELETE FROM kitchen_stock WHERE id=?", (stock_id,))
    conn.commit()
    conn.close()
    flash('Stock item deleted.')
    return redirect(url_for('kitchen_stock'))


# ✅ KITCHEN STOCK HISTORY
@app.route('/kitchen_stock_history/<string:range_type>')
def kitchen_stock_history(range_type):
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    conn = create_connection()
    cursor = conn.cursor()

    today = datetime.today()
    if range_type == 'today':
        start = today.replace(hour=0, minute=0, second=0, microsecond=0)
    elif range_type == 'week':
        start = today - timedelta(days=today.weekday())
    elif range_type == 'month':
        start = today.replace(day=1)
    else:
        flash('Invalid range type')
        conn.close()
        return redirect(url_for('kitchen_stock'))

    cursor.execute("""
        SELECT h.id,
               COALESCE(h.stock_name, s.name) AS name,
               h.action, h.quantity, h.unit, h.note, h.created_at
        FROM kitchen_stock_history h
        LEFT JOIN kitchen_stock s ON h.stock_id = s.id
        WHERE h.created_at >= ?
        ORDER BY h.created_at DESC
    """, (start,))
    rows = cursor.fetchall()
    conn.close()

    history = [dict(row) for row in rows]
    return render_template('kitchen_stock_history.html', history=history, range_type=range_type)


# ✅ DAILY REPORT
@app.route('/daily_report', methods=['GET', 'POST'])
def daily_report():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    today = datetime.today()
    default_start = (today - timedelta(days=7)).strftime("%Y-%m-%d")
    default_end = today.strftime("%Y-%m-%d")

    start_date_str = default_start
    end_date_str = default_end

    if request.method == 'POST':
        start_date_str = request.form.get('start_date', default_start)
        end_date_str = request.form.get('end_date', default_end)
    elif 'start_date' in request.args:
        start_date_str = request.args.get('start_date', default_start)
        end_date_str = request.args.get('end_date', default_end)

    try:
        start_date = datetime.strptime(start_date_str, "%Y-%m-%d").replace(hour=0, minute=0, second=0)
        end_date = datetime.strptime(end_date_str, "%Y-%m-%d").replace(hour=23, minute=59, second=59)
    except:
        start_date = datetime.strptime(default_start, "%Y-%m-%d").replace(hour=0, minute=0, second=0)
        end_date = datetime.strptime(default_end, "%Y-%m-%d").replace(hour=23, minute=59, second=59)
        start_date_str = default_start
        end_date_str = default_end

    conn = create_connection()
    cursor = conn.cursor()

    # 1. Orders Summary
    cursor.execute("""
        SELECT
            COUNT(*) AS total_orders,
            COALESCE(SUM(total_amount - COALESCE(refunded_amount, 0)), 0) AS total_sales,
            SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed_orders,
            SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled_orders,
            SUM(CASE WHEN status = 'returned' THEN 1 ELSE 0 END) AS returned_orders,
            SUM(CASE WHEN status = 'edited' THEN 1 ELSE 0 END) AS edited_orders,
            COALESCE(SUM(CASE WHEN status = 'cancelled' THEN total_amount ELSE 0 END), 0) AS cancelled_amount,
            COALESCE(SUM(CASE WHEN status = 'returned' THEN refunded_amount ELSE 0 END), 0) AS returned_amount,
            COALESCE(AVG(total_amount - COALESCE(refunded_amount, 0)), 0) AS average_order_value
        FROM orders
        WHERE created_at BETWEEN ? AND ?
    """, (start_date, end_date))
    order_summary = dict(cursor.fetchone())

    # 2. Order Type Breakdown
    cursor.execute("""
        SELECT order_type, COUNT(*) as count,
               COALESCE(SUM(total_amount - COALESCE(refunded_amount, 0)), 0) as amount
        FROM orders
        WHERE created_at BETWEEN ? AND ? AND status NOT IN ('cancelled')
        GROUP BY order_type
        ORDER BY amount DESC
    """, (start_date, end_date))
    order_type_breakdown = [dict(row) for row in cursor.fetchall()]

    # 3. Daily Sales Trend
    cursor.execute("""
        SELECT DATE(created_at) as sale_date,
               COUNT(*) as order_count,
               COALESCE(SUM(total_amount - COALESCE(refunded_amount, 0)), 0) as sales_amount
        FROM orders
        WHERE created_at BETWEEN ? AND ? AND status NOT IN ('cancelled')
        GROUP BY DATE(created_at)
        ORDER BY sale_date
    """, (start_date, end_date))
    daily_trend = [dict(row) for row in cursor.fetchall()]

    # 4. Hourly Sales Trend
    cursor.execute("""
        SELECT strftime('%H', created_at) as hour,
               COUNT(*) as order_count,
               COALESCE(SUM(total_amount - COALESCE(refunded_amount, 0)), 0) as sales_amount,
               COALESCE(AVG(total_amount - COALESCE(refunded_amount, 0)), 0) as avg_order_value
        FROM orders
        WHERE created_at BETWEEN ? AND ? AND status NOT IN ('cancelled')
        GROUP BY strftime('%H', created_at)
        ORDER BY hour
    """, (start_date, end_date))
    hourly_trend = [dict(row) for row in cursor.fetchall()]

    # 5. Top Selling Products
    cursor.execute("""
        SELECT p.name,
               COALESCE(v.variant_name, 'Standard') as variant_name,
               SUM(oi.quantity) as total_quantity,
               SUM(oi.quantity * COALESCE(v.price, p.price)) as total_value,
               COALESCE(v.price, p.price) as unit_price
        FROM order_items oi
        JOIN orders o ON oi.order_id = o.id
        LEFT JOIN products p ON oi.product_id = p.id
        LEFT JOIN product_variants v ON oi.variant_id = v.id
        WHERE o.created_at BETWEEN ? AND ?
          AND o.status NOT IN ('cancelled')
          AND p.id IS NOT NULL
        GROUP BY oi.product_id, oi.variant_id
        ORDER BY p.name, variant_name
    """, (start_date, end_date))
    complete_products = [dict(row) for row in cursor.fetchall()]

    # 6. Kitchen Stock Activity - SQLite mein GROUP_CONCAT alag hai
    cursor.execute("""
        SELECT action, SUM(quantity) as total_qty, unit, COUNT(*) as activity_count,
               GROUP_CONCAT(DISTINCT stock_name) as items
        FROM kitchen_stock_history
        WHERE created_at BETWEEN ? AND ?
        GROUP BY action, unit
        ORDER BY action
    """, (start_date, end_date))
    stock_summary = [dict(row) for row in cursor.fetchall()]

    # 7. Detailed Orders
    cursor.execute("""
        SELECT id, total_amount, order_type, status, refunded_amount,
               (total_amount - COALESCE(refunded_amount, 0)) as net_amount,
               created_at, extra_info
        FROM orders
        WHERE created_at BETWEEN ? AND ?
        ORDER BY created_at DESC
    """, (start_date, end_date))
    date_range_orders = [dict(row) for row in cursor.fetchall()]

    # 8. Daily Summary for chart
    cursor.execute("""
        SELECT DATE(created_at) as date,
               COUNT(*) as orders,
               COALESCE(SUM(total_amount - COALESCE(refunded_amount, 0)), 0) as revenue
        FROM orders
        WHERE created_at BETWEEN ? AND ? AND status NOT IN ('cancelled')
        GROUP BY DATE(created_at)
        ORDER BY date
    """, (start_date, end_date))
    daily_summary = [dict(row) for row in cursor.fetchall()]

    # 9. Best Day
    cursor.execute("""
        SELECT DATE(created_at) as best_day,
               COALESCE(SUM(total_amount - COALESCE(refunded_amount, 0)), 0) as day_revenue
        FROM orders
        WHERE created_at BETWEEN ? AND ? AND status NOT IN ('cancelled')
        GROUP BY DATE(created_at)
        ORDER BY day_revenue DESC
        LIMIT 1
    """, (start_date, end_date))
    row = cursor.fetchone()
    best_day = dict(row) if row else None

    conn.close()

    date_range_days = (end_date - start_date).days + 1
    chart_labels = [str(row['date']) for row in daily_summary]
    chart_orders = [row['orders'] for row in daily_summary]
    chart_revenue = [float(row['revenue']) for row in daily_summary]

    return render_template(
        'daily_report.html',
        order_summary=order_summary,
        order_type_breakdown=order_type_breakdown,
        daily_trend=daily_trend,
        hourly_trend=hourly_trend,
        complete_products=complete_products,
        stock_summary=stock_summary,
        date_range_orders=date_range_orders,
        daily_summary=daily_summary,
        best_day=best_day,
        start_date=start_date_str,
        end_date=end_date_str,
        date_range_days=date_range_days,
        chart_labels=chart_labels,
        chart_orders=chart_orders,
        chart_revenue=chart_revenue,
        default_start=default_start,
        default_end=default_end,
        datetime=datetime,
        timedelta=timedelta
    )


# ✅ KITCHEN DISPLAY
@app.route('/kitchen_simple')
def kitchen_simple():
    conn = create_connection()
    cursor = conn.cursor()

    time_threshold = datetime.now() - timedelta(hours=1)

    cursor.execute("""
        SELECT o.id, o.created_at, o.order_type, o.extra_info,
               p.name as product_name, v.variant_name, oi.quantity
        FROM orders o
        JOIN order_items oi ON o.id = oi.order_id
        LEFT JOIN products p ON oi.product_id = p.id
        LEFT JOIN product_variants v ON oi.variant_id = v.id
        WHERE o.created_at >= ? AND o.status NOT IN ('cancelled')
        ORDER BY o.created_at DESC, o.id DESC
    """, (time_threshold,))

    rows = cursor.fetchall()
    conn.close()

    orders = [dict(row) for row in rows]
    return render_template('kitchen_simple.html', orders=orders, now=datetime.now())


# ✅ SERVICE CHARGES SETTINGS
@app.route('/service_charges_settings', methods=['GET', 'POST'])
def service_charges_settings():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    conn = create_connection()
    cursor = conn.cursor()

    if request.method == 'POST':
        service_percent = float(request.form.get('service_percent', 0))
        cursor.execute("UPDATE service_settings SET service_percent=? WHERE id=1", (service_percent,))
        conn.commit()
        flash(f"✅ Service charges updated to {service_percent}%")

    cursor.execute("SELECT service_percent FROM service_settings WHERE id=1")
    row = cursor.fetchone()
    current_percent = row['service_percent'] if row else 0
    conn.close()

    return render_template('service_charges_settings.html', current_percent=current_percent)


# ✅ LOGOUT
@app.route('/logout')
def logout():
    session.pop('admin', None)
    flash("You have been logged out")
    return redirect(url_for('home'))



@app.route('/static/manifest.json')
def manifest():
    return app.send_static_file('manifest.json')

@app.route('/static/sw.js')
def service_worker():
    response = app.send_static_file('sw.js')
    response.headers['Content-Type'] = 'application/javascript'
    return response

# ✅ APP START - Browser automatically khulega
import webview

def run_flask():
    app.run(debug=False, host='0.0.0.0', port=5000, use_reloader=False)

if __name__ == '__main__':
    # Flask ko background mein chalao
    t = threading.Thread(target=run_flask)
    t.daemon = True
    t.start()
    
    # Thoda wait karo Flask start hone ke liye
    time.sleep(2)
    
    # Desktop window mein kholo - browser nahi!
    webview.create_window(
        "Alfredough POS",           # Window title
        "http://127.0.0.1:5000",    # Flask URL
        width=1200,
        height=750,
        resizable=True,
        min_size=(800, 600)
    )
    webview.start()

    #pyinstaller --onefile --windowed --name "AlfredoughPOS" --add-data "templates;templates" --hidden-import=flask --hidden-import=webview --hidden-import=sqlite3 app.py    