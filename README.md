# Alfredough POS

Install Flask and pywebview with Python pip.

Before running app.py, create %LOCALAPPDATA%\AlfredoughPOS\config.json as a JSON object with the fields below.

- secret_key is a private random string for Flask sessions. Generate one with python -c "import secrets; print(secrets.token_hex(32))".
- admin_username and admin_password are used to create the first admin on a new database. Existing database credentials are stored in that database.