import sqlite3

def check_columns():
    try:
        conn = sqlite3.connect('pharmacy.db')
        cursor = conn.cursor()
        
        # Check the 'sales' table structure
        cursor.execute("PRAGMA table_info(sales);")
        columns = cursor.fetchall()
        
        print("\n--- SALES TABLE COLUMNS ---")
        for col in columns:
            # col[1] is the name, col[2] is the data type
            print(f"Column Name: {col[1]} | Type: {col[2]}")
        
        conn.close()
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    check_columns()