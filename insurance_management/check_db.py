import mysql.connector

try:
    # Connect to database
    conn = mysql.connector.connect(
        host='localhost',
        user='root',
        password='',
        database='insurance_db'
    )
    cursor = conn.cursor(dictionary=True)
    
    print("=== DATABASE CHECK ===\n")
    
    # Check if admins table exists
    cursor.execute("SHOW TABLES LIKE 'admins'")
    if cursor.fetchone():
        print("✓ admins table exists")
        
        # Get all admins
        cursor.execute("SELECT * FROM admins")
        admins = cursor.fetchall()
        
        if admins:
            print(f"\nFound {len(admins)} admin(s):")
            for admin in admins:
                print(f"\n--- Admin ID: {admin['id']} ---")
                print(f"Username: {admin['username']}")
                print(f"Email: {admin['email']}")
                print(f"Full Name: {admin['full_name']}")
                print(f"Created: {admin['created_at']}")
                print(f"Password Hash: {admin['password'][:50]}...")
        else:
            print("\n✗ No admin records found!")
            
            # Insert a new admin
            from werkzeug.security import generate_password_hash
            password = "admin123"
            hashed = generate_password_hash(password)
            
            cursor.execute("""
                INSERT INTO admins (username, email, password, full_name) 
                VALUES (%s, %s, %s, %s)
            """, ('admin', 'admin@insurance.com', hashed, 'System Admin'))
            conn.commit()
            print("✓ New admin created with password 'admin123'")
    else:
        print("✗ admins table does not exist!")
        
except Exception as e:
    print(f"Error: {e}")
finally:
    if 'cursor' in locals():
        cursor.close()
    if 'conn' in locals():
        conn.close()