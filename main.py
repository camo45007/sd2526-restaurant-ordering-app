from flask import Flask, request, session, redirect, url_for, render_template
import mysql.connector
from werkzeug.security import generate_password_hash, check_password_hash
import firebase_admin
from firebase_admin import credentials, db
import random

app = Flask(__name__)
app.secret_key = "sd-assignment-secret-key"

# taglines used in auth pages
AUTH_TAGLINES = [
    "I'm gonna get the smashburger",
    "Hurry up, you're hungry."
]

def get_db_connection():
    return mysql.connector.connect(
        host="34.116.206.165",
        user="root",
        password="SDE45007",
        database="restaurant"
    )

cred = credentials.Certificate("firebase-credentials.json")
firebase_admin.initialize_app(cred, {
    "databaseURL": "https://sd-assignement-firebase-default-rtdb.europe-west1.firebasedatabase.app"
})

def get_next_order_number():
    # after 100 orders, wraps back to 0
    db_conn = get_db_connection()
    cursor = db_conn.cursor()
    cursor.execute("SELECT order_number FROM orders ORDER BY id DESC LIMIT 1")
    last = cursor.fetchone()
    cursor.close()
    db_conn.close()
    last_number = last[0] if last and last[0] is not None else -1
    return (last_number + 1) % 101

def get_cart_count():
    return len(session.get("cart", []))

@app.route("/")
def home():
    return redirect(url_for("login"))

@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    tagline = random.choice(AUTH_TAGLINES)
    
    if request.method == "POST":
        username = request.form["username"]
        password = request.form["password"]

        db_conn = get_db_connection()
        cursor = db_conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM users WHERE username = %s", (username,))
        user = cursor.fetchone()
        cursor.close()
        db_conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("menu"))

        error = "Invalid username or password"

    return render_template("login.html", error=error, tagline=tagline)

@app.route("/register", methods=["GET", "POST"])
def register():
    error = None
    success = None
    tagline = random.choice(AUTH_TAGLINES)
    
    if request.method == "POST":
        username = request.form["username"].strip()
        password = request.form["password"]
        confirm_password = request.form["confirm_password"]
        if len(username) < 3:
            error = "Username must be at least 3 characters"
        elif len(password) < 6:
            error = "Password must be at least 6 characters"
        elif password != confirm_password:
            error = "Passwords do not match"
        else:
            db_conn = get_db_connection()
            cursor = db_conn.cursor(dictionary=True)
            
            cursor.execute("SELECT id FROM users WHERE username = %s", (username,))
            existing_user = cursor.fetchone()
            
            if existing_user:
                error = "Username already taken"
                cursor.close()
                db_conn.close()
            else:
                password_hash = generate_password_hash(password)
                cursor.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s)",
                    (username, password_hash, "customer")
                )
                db_conn.commit()
                cursor.close()
                db_conn.close()
                
                success = "Account created successfully! You can now log in."
    
    return render_template("register.html", error=error, success=success, tagline=tagline)

@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        return redirect(url_for("login"))
    if session.get("role") != "admin":
        return "Access denied! Admins only."

    db_conn = get_db_connection()
    cursor = db_conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT orders.id, orders.user_id, users.username, orders.item, orders.quantity, 
               orders.status, orders.created_at, orders.order_number, orders.notes
        FROM orders
        JOIN users ON orders.user_id = users.id
        ORDER BY orders.created_at DESC
    """)
    orders = cursor.fetchall()
    cursor.close()
    db_conn.close()

    return render_template("dashboard.html", 
                          orders=orders, 
                          cart_count=get_cart_count())

@app.route("/update_order_status/<int:order_id>/<new_status>")
def update_order_status(order_id, new_status):
    if "user_id" not in session or session.get("role") != "admin":
        return "Access denied!"
    
    valid_statuses = ['pending', 'preparing', 'ready', 'completed']
    if new_status not in valid_statuses:
        return "Invalid status"

    db_conn = get_db_connection()
    cursor = db_conn.cursor()
    cursor.execute("UPDATE orders SET status = %s WHERE id = %s", (new_status, order_id))
    db_conn.commit()
    cursor.close()
    db_conn.close()
    return redirect(url_for("dashboard"))

@app.route("/complete_order/<int:order_id>")
def complete_order(order_id):
    return redirect(url_for("update_order_status", order_id=order_id, new_status="completed"))

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/menu")
def menu():
    if "user_id" not in session:
        return redirect(url_for("login"))

    taglines = [
        "Mmmmm I want it all.",
        "Bububububububurgerrr",
        "You want fries with that?",
        "Your burger, made for you.",
        "Best burger in Bournemouth, period."
    ]
    tagline = random.choice(taglines)

    # get menu data from firebase
    categories_ref = db.reference("/menu/categories")
    items_ref = db.reference("/menu/items")
    combos_ref = db.reference("/menu/combos")
    
    categories = categories_ref.get() or {}
    items = items_ref.get() or {}
    combos = combos_ref.get() or {}

    sorted_categories = sorted(categories.items(), key=lambda x: x[1].get("order", 99))
    
    featured_combo = None
    featured_combo_id = None
    for combo_id, combo_data in combos.items():
        if combo_data.get("featured") and combo_data.get("available", True):
            featured_combo = combo_data
            featured_combo_id = combo_id
            break

    return render_template("menu.html",
                          categories=sorted_categories,
                          items=list(items.items()),
                          combos=combos,
                          featured_combo=featured_combo,
                          featured_combo_id=featured_combo_id,
                          tagline=tagline,
                          cart_count=get_cart_count())

@app.route("/order/<item_id>", methods=["GET", "POST"])
def order_item(item_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    ref = db.reference(f"/menu/items/{item_id}")
    item_data = ref.get()
    if not item_data:
        return "Item not found"

    item_name = item_data.get("name", item_id)
    has_sizes = "sizes" in item_data
    has_options = "options" in item_data

    if request.method == "POST":
        quantity = int(request.form.get("quantity", 1))
        
        if has_sizes:
            selected_size = request.form.get("size")
            size_data = item_data["sizes"].get(selected_size, {})
            price = size_data.get("price", 0)
            size_name = size_data.get("name", selected_size)
        else:
            selected_size = None
            size_name = None
            price = item_data.get("price", 0)
        
        selected_options = [k for k, v in request.form.items() 
                          if k not in ["quantity", "size"] and v == "on"]

        cart_items = session.get("cart", [])
        cart_items.append({
            "item_id": item_id,
            "name": item_name,
            "size": size_name,
            "price": price,
            "quantity": quantity,
            "options": selected_options
        })
        session["cart"] = cart_items
        return redirect(url_for("menu"))

    return render_template("order_item.html",
                          item_id=item_id,
                          item_name=item_name,
                          item_data=item_data,
                          has_sizes=has_sizes,
                          has_options=has_options,
                          cart_count=get_cart_count())

@app.route("/order_combo/<combo_id>", methods=["GET", "POST"])
def order_combo(combo_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    combo_ref = db.reference(f"/menu/combos/{combo_id}")
    combo_data = combo_ref.get()
    if not combo_data:
        return "Combo not found"

    items_ref = db.reference("/menu/items")
    all_items = items_ref.get() or {}
    
    combo_name = combo_data.get("name", combo_id)
    discount_percent = combo_data.get("discount_percent", 0)
    includes = combo_data.get("includes", {})
    
    main_id = includes.get("main")
    side_id = includes.get("side")
    drink_id = includes.get("drink")
    
    main_item = all_items.get(main_id) if main_id else None
    side_item = all_items.get(side_id) if side_id else None
    drink_item = all_items.get(drink_id) if drink_id else None

    if request.method == "POST":
        quantity = int(request.form.get("quantity", 1))
        
        total_price = 0
        combo_details = []
        main_options = []
        
        if main_item:
            main_options = [k.replace("main_", "") for k, v in request.form.items() 
                          if k.startswith("main_") and v == "on"]
            if "sizes" in main_item:
                size_key = "medium" if "medium" in main_item["sizes"] else list(main_item["sizes"].keys())[0]
                total_price += main_item["sizes"][size_key].get("price", 0)
            else:
                total_price += main_item.get("price", 0)
            combo_details.append(f"{main_item.get('name', main_id)}")
        
        if side_item:
            selected_side_size = request.form.get("side_size", "medium")
            if "sizes" in side_item:
                size_data = side_item["sizes"].get(selected_side_size, {})
                total_price += size_data.get("price", 0)
                combo_details.append(f"{side_item.get('name', side_id)} ({size_data.get('name', selected_side_size)})")
            else:
                total_price += side_item.get("price", 0)
                combo_details.append(f"{side_item.get('name', side_id)}")
        
        if drink_item:
            selected_drink_size = request.form.get("drink_size", "medium")
            if "sizes" in drink_item:
                size_data = drink_item["sizes"].get(selected_drink_size, {})
                total_price += size_data.get("price", 0)
                combo_details.append(f"{drink_item.get('name', drink_id)} ({size_data.get('name', selected_drink_size)})")
            else:
                total_price += drink_item.get("price", 0)
                combo_details.append(f"{drink_item.get('name', drink_id)}")
        
        discounted_price = total_price * (1 - discount_percent / 100)
        
        cart_items = session.get("cart", [])
        cart_items.append({
            "item_id": combo_id,
            "name": combo_name,
            "is_combo": True,
            "combo_items": combo_details,
            "price": round(discounted_price, 2),
            "quantity": quantity,
            "options": main_options
        })
        session["cart"] = cart_items
        return redirect(url_for("menu"))

    return render_template("order_combo.html",
                          combo_id=combo_id,
                          combo_name=combo_name,
                          combo_data=combo_data,
                          discount_percent=discount_percent,
                          main_item=main_item,
                          side_item=side_item,
                          drink_item=drink_item,
                          cart_count=get_cart_count())

@app.route("/cart")
def cart():
    if "user_id" not in session:
        return redirect(url_for("login"))
    
    cart_items = session.get("cart", [])
    total = sum(item.get('price', 0) * item.get('quantity', 1) for item in cart_items)
    
    return render_template("cart.html",
                          cart_items=cart_items,
                          total=total,
                          cart_count=get_cart_count())

@app.route("/remove_cart/<int:idx>")
def remove_cart(idx):
    if "user_id" not in session:
        return redirect(url_for("login"))
    
    cart_items = session.get("cart", [])
    if 0 <= idx < len(cart_items):
        cart_items.pop(idx)
        session["cart"] = cart_items

    return redirect(url_for("cart"))

@app.route("/checkout", methods=["GET", "POST"])
def checkout():
    if "user_id" not in session:
        return redirect(url_for("login"))
    
    cart_items = session.get("cart", [])
    
    if not cart_items:
        return render_template("checkout.html", 
                              cart_items=[], 
                              total=0,
                              cart_count=0)

    total = sum(item.get('price', 0) * item.get('quantity', 1) for item in cart_items)

    if request.method == "POST":
        order_type = request.form.get("order_type", "takeaway")
        order_number = get_next_order_number()
        
        db_conn = get_db_connection()
        cursor = db_conn.cursor()
        
        for item in cart_items:
            notes_parts = []
            if item.get('size'):
                notes_parts.append(f"Size: {item['size']}")
            if item.get('is_combo') and item.get('combo_items'):
                notes_parts.append(f"Combo: {', '.join(item['combo_items'])}")
            if item.get('options'):
                notes_parts.append(f"Options: {', '.join(item['options'])}")
            notes_parts.append(f"Type: {order_type}")
            notes_str = " | ".join(notes_parts)
            
            cursor.execute(
                "INSERT INTO orders (user_id, item, quantity, notes, order_number, status) VALUES (%s, %s, %s, %s, %s, 'pending')",
                (session["user_id"], item['name'], item.get('quantity', 1), notes_str, order_number)
            )
        
        db_conn.commit()
        cursor.close()
        db_conn.close()
        
        session["cart"] = []
        
        return render_template("order_confirmation.html",
                              order_number=order_number,
                              order_type=order_type,
                              cart_count=0)

    return render_template("checkout.html",
                          cart_items=cart_items,
                          total=total,
                          cart_count=get_cart_count())

@app.route("/remove_checkout/<int:idx>")
def remove_checkout(idx):
    if "user_id" not in session:
        return redirect(url_for("login"))
    
    cart_items = session.get("cart", [])
    if 0 <= idx < len(cart_items):
        cart_items.pop(idx)
        session["cart"] = cart_items

    return redirect(url_for("checkout"))

@app.route("/order_history")
def order_history():
    if "user_id" not in session:
        return redirect(url_for("login"))
    
    db_conn = get_db_connection()
    cursor = db_conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT item, quantity, notes, order_number, status, created_at
        FROM orders
        WHERE user_id = %s
        ORDER BY created_at DESC
        LIMIT 50
    """, (session["user_id"],))
    orders = cursor.fetchall()
    cursor.close()
    db_conn.close()
    
    order_groups = {}
    for order in orders:
        order_num = order.get('order_number', 0)
        if order_num not in order_groups:
            order_groups[order_num] = {
                'items': [],
                'status': order['status'],
                'created_at': order['created_at']
            }
        order_groups[order_num]['items'].append(order)
    
    return render_template("order_history.html",
                          order_groups=order_groups,
                          cart_count=get_cart_count())

if __name__ == "__main__":
    app.run(debug=True)
