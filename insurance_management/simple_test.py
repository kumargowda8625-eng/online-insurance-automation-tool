from werkzeug.security import generate_password_hash, check_password_hash

# Simple test
password = "admin123"
hashed = generate_password_hash(password)
print(f"Password: {password}")
print(f"Generated Hash: {hashed}")
print(f"Verification test: {check_password_hash(hashed, password)}")

# Save this hash to use in SQL
print("\nCopy this SQL command:")
print(f"INSERT INTO admins (username, email, password, full_name) VALUES")
print(f"('admin', 'admin@insurance.com', '{hashed}', 'System Admin');")