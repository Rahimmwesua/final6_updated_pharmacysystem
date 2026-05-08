import sqlite3
from werkzeug.security import generate_password_hash

def create_initial_admin():
    # Ensure this matches the database name used in your Flask app (e.g., 'database.db' or 'pharmacy.db')
    conn = sqlite3.connect('pharmacy.db') 
    c = conn.cursor()
    
    # 1. Prepare the data to match the new schema
    name = "System Admin"
    email = "admin@pharmacy.com"
    username = "admin" # Added username column
    password = "YourSecurePassword123"
    role = "admin"
    phone = "000-000-0000" # Added phone column
    location = "Main Branch" # Added location column
    profile_pic = "default.png" # Added profile_pic column
    
    hashed_pw = generate_password_hash(password)
    
    try:
        # 2. Updated INSERT statement with all 8 columns
        c.execute("""
            INSERT INTO users (name, email, username, password, role, phone, location, profile_pic) 
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (name, email, username, hashed_pw, role, phone, location, profile_pic))
        
        conn.commit()
        print(f"Admin '{username}' created successfully.")
        
    except sqlite3.IntegrityError:
        print("Error: An admin with that username or email already exists.")
    except sqlite3.OperationalError as e:
        print(f"Database Error: {e}. Make sure you have updated your table columns first!")
    finally:
        conn.close()

if __name__ == "__main__":
    create_initial_admin()