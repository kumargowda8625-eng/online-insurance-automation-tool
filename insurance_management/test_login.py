"""
Insurance Management System - Admin Login Test and Fix Script
Run this script to diagnose and fix admin login issues
"""

from werkzeug.security import generate_password_hash, check_password_hash
import mysql.connector
import sys
import os

# Colors for terminal output
class Colors:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    END = '\033[0m'
    BOLD = '\033[1m'

def print_header(text):
    print(f"\n{Colors.HEADER}{Colors.BOLD}{'='*60}{Colors.END}")
    print(f"{Colors.HEADER}{Colors.BOLD}{text.center(60)}{Colors.END}")
    print(f"{Colors.HEADER}{Colors.BOLD}{'='*60}{Colors.END}\n")

def print_success(text):
    print(f"{Colors.GREEN}✓ {text}{Colors.END}")

def print_error(text):
    print(f"{Colors.RED}✗ {text}{Colors.END}")

def print_warning(text):
    print(f"{Colors.YELLOW}⚠ {text}{Colors.END}")

def print_info(text):
    print(f"{Colors.BLUE}ℹ {text}{Colors.END}")

def main():
    print_header("INSURANCE MANAGEMENT SYSTEM - ADMIN LOGIN FIXER")
    
    # Configuration
    DB_CONFIG = {
        'host': 'localhost',
        'user': 'root',
        'password': '',
        'database': 'insurance_db'
    }
    
    TEST_PASSWORD = "admin123"
    
    # Generate a new hash
    new_hash = generate_password_hash(TEST_PASSWORD)
    print_success(f"Generated new hash for password '{TEST_PASSWORD}'")
    print_info(f"Hash: {new_hash[:60]}...")
    
    try:
        # Connect to database
        print_info("\nConnecting to MySQL database...")
        conn = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor(dictionary=True)
        print_success("Database connection established")
        
        # Check if database is selected correctly
        cursor.execute("SELECT DATABASE() as db")
        current_db = cursor.fetchone()['db']
        print_info(f"Current database: {current_db}")
        
        # Check if admins table exists
        cursor.execute("SHOW TABLES LIKE 'admins'")
        if not cursor.fetchone():
            print_error("admins table does not exist!")
            print_info("Creating admins table...")
            
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS admins (
                    id INT PRIMARY KEY AUTO_INCREMENT,
                    username VARCHAR(50) UNIQUE NOT NULL,
                    email VARCHAR(100) UNIQUE NOT NULL,
                    password VARCHAR(255) NOT NULL,
                    full_name VARCHAR(100),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()
            print_success("admins table created successfully")
        
        # Get all admin records
        cursor.execute("SELECT * FROM admins")
        admins = cursor.fetchall()
        
        if not admins:
            print_warning("\nNo admin records found!")
            print_info("Creating new admin user...")
            
            cursor.execute("""
                INSERT INTO admins (username, email, password, full_name) 
                VALUES (%s, %s, %s, %s)
            """, ('admin', 'admin@insurance.com', new_hash, 'System Admin'))
            conn.commit()
            print_success("Admin user created successfully")
            
            # Fetch the new admin
            cursor.execute("SELECT * FROM admins WHERE username = 'admin'")
            admins = cursor.fetchall()
        
        print_header("ADMIN RECORDS FOUND")
        
        for i, admin in enumerate(admins, 1):
            print(f"\n{Colors.BOLD}--- Admin Record #{i} ---{Colors.END}")
            print(f"ID: {admin['id']}")
            print(f"Username: {admin['username']}")
            print(f"Email: {admin['email']}")
            print(f"Full Name: {admin['full_name']}")
            print(f"Created: {admin.get('created_at', 'N/A')}")
            print(f"Password Hash: {admin['password'][:50]}...")
            
            # Test the password
            print_info(f"\nTesting password '{TEST_PASSWORD}'...")
            
            try:
                result = check_password_hash(admin['password'], TEST_PASSWORD)
                
                if result:
                    print_success(f"Password verification SUCCESSFUL!")
                else:
                    print_error(f"Password verification FAILED!")
                    
                    # Check if it's a plain text password
                    if admin['password'] == TEST_PASSWORD:
                        print_warning("Password is stored in plain text! Updating to hash...")
                        cursor.execute(
                            "UPDATE admins SET password = %s WHERE id = %s",
                            (new_hash, admin['id'])
                        )
                        conn.commit()
                        print_success("Password updated to hash format")
                        
                        # Verify the update
                        cursor.execute("SELECT password FROM admins WHERE id = %s", (admin['id'],))
                        updated = cursor.fetchone()
                        if check_password_hash(updated['password'], TEST_PASSWORD):
                            print_success("New hash verified successfully")
                    else:
                        print_warning("Updating with new hash...")
                        cursor.execute(
                            "UPDATE admins SET password = %s WHERE id = %s",
                            (new_hash, admin['id'])
                        )
                        conn.commit()
                        print_success("Password hash updated")
                        
                        # Verify the update
                        cursor.execute("SELECT password FROM admins WHERE id = %s", (admin['id'],))
                        updated = cursor.fetchone()
                        if check_password_hash(updated['password'], TEST_PASSWORD):
                            print_success("New hash verified successfully")
            except Exception as e:
                print_error(f"Error testing password: {str(e)}")
                print_warning("This might be due to an invalid hash format")
                print_info("Updating with new hash...")
                
                cursor.execute(
                    "UPDATE admins SET password = %s WHERE id = %s",
                    (new_hash, admin['id'])
                )
                conn.commit()
                print_success("Password hash updated")
        
        # Final verification
        print_header("FINAL VERIFICATION")
        
        cursor.execute("SELECT * FROM admins WHERE username = 'admin'")
        final_admin = cursor.fetchone()
        
        if final_admin:
            print_success("Admin record exists")
            print(f"Username: {final_admin['username']}")
            print(f"Email: {final_admin['email']}")
            
            # Test the password one last time
            final_test = check_password_hash(final_admin['password'], TEST_PASSWORD)
            if final_test:
                print_success(f"Password '{TEST_PASSWORD}' verifies correctly")
            else:
                print_error(f"Password verification still failing!")
                print_info("Manual fix required. Please run the SQL below:")
                print(f"\n{Colors.YELLOW}COPY AND RUN THIS SQL IN phpMyAdmin:{Colors.END}")
                print(f"""
-- Run this SQL in phpMyAdmin
USE insurance_db;
DELETE FROM admins WHERE username = 'admin';
INSERT INTO admins (username, email, password, full_name) VALUES 
('admin', 'admin@insurance.com', '{new_hash}', 'System Admin');
SELECT * FROM admins;
                """)
        
        print_header("LOGIN INSTRUCTIONS")
        print(f"{Colors.GREEN}✓ Database: {DB_CONFIG['database']}{Colors.END}")
        print(f"{Colors.GREEN}✓ Table: admins{Colors.END}")
        print(f"{Colors.GREEN}✓ Admin record: {'FOUND' if final_admin else 'NOT FOUND'}{Colors.END}")
        print(f"\n{Colors.BOLD}📝 LOGIN WITH THESE CREDENTIALS:{Colors.END}")
        print(f"   Username: {Colors.BOLD}admin{Colors.END}")
        print(f"   Password: {Colors.BOLD}{TEST_PASSWORD}{Colors.END}")
        print(f"\n{Colors.BOLD}⚡ NEXT STEPS:{Colors.END}")
        print("1. Restart your Flask application")
        print("2. Go to http://127.0.0.1:5000/admin/login")
        print("3. Enter the credentials above")
        
    except mysql.connector.Error as err:
        print_error(f"MySQL Error: {err}")
        print_warning("\nTroubleshooting tips:")
        print("1. Make sure XAMPP MySQL is running")
        print("2. Check if database 'insurance_db' exists")
        print("3. Verify MySQL credentials:")
        print("   - Host: localhost")
        print("   - User: root")
        print("   - Password: (empty)")
        print("4. Try creating the database manually in phpMyAdmin")
        
    except Exception as e:
        print_error(f"Unexpected error: {e}")
        import traceback
        traceback.print_exc()
        
    finally:
        if 'cursor' in locals():
            cursor.close()
        if 'conn' in locals():
            conn.close()
            print_success("\nDatabase connection closed")
    
    print_header("SCRIPT COMPLETED")
    input(f"{Colors.BOLD}Press Enter to exit...{Colors.END}")

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print_warning("\n\nScript interrupted by user")
        sys.exit(0)
    except Exception as e:
        print_error(f"Fatal error: {e}")
        sys.exit(1)