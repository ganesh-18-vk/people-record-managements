# People Record Management System

A small, browser-based records application intended for use by several computers on the **same trusted office network**. One Windows PC runs the server; staff open it in a browser from other PCs.

## Included features

- Login-protected dashboard
- Add, view, edit and delete person records
- Name, phone, optional Aadhaar, date of birth, address and notes
- Multiple PDF/JPG/PNG document uploads per person
- Private document downloads (login required)
- Search by name, phone or Aadhaar last four digits
- CSV export that opens in Microsoft Excel
- PostgreSQL database and persistent document storage
- Aadhaar encrypted in the database using Fernet; the table shows only its last four digits

## Important security notes

This is a starter application, not a certified production system. Before using real identity documents:
1. Obtain appropriate consent and collect only information genuinely required.
2. Keep it on a trusted, access-controlled office network. Do not expose port 8000 to the public internet.
3. Use strong unique passwords, restrict Windows access to the server PC, and keep Windows/firewall updated.
4. Back up both the PostgreSQL database and uploaded-documents volume, and test restoring backups.
5. Keep `.env` and its encryption key private. If `FERNET_KEY` is lost, stored Aadhaar values cannot be decrypted. If it is changed, existing encrypted values cannot be read.
6. For internet/remote access, use HTTPS, a properly configured reverse proxy/VPN, security review and stronger operational controls.
7. This version has basic shared-user access; it does not yet include per-record permissions, audit history or administrator screens.

## Install on Windows (server PC)

### 1. Install Docker Desktop
Install Docker Desktop for Windows and start it. A restart may be required.

### 2. Prepare environment settings
Extract this ZIP to a folder such as `C:\PeopleRecords`.

Copy `.env.example` to `.env`. Generate three secrets in PowerShell (with Python installed):

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Use one output for `SECRET_KEY`, another for `DB_PASSWORD`. Generate the encryption key with:

```powershell
docker run --rm python:3.12-slim sh -c "pip install -q cryptography && python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'"
```

Paste the generated values into `.env`. Do not share `.env` or the encryption key.

### 3. Start the application
Open PowerShell in the extracted folder and run:

```powershell
docker compose up -d --build
```

Wait for the containers to start. The application listens on port 8000.

### 4. Create the first login
Run:

```powershell
docker compose exec web flask --app app create-user
```

Enter a username, a strong password of at least 12 characters, and answer `y` to make the first account an administrator.

### 5. Open it on the server PC
Visit:

```text
http://localhost:8000
```

Sign in with the account you created.

### 6. Connect other office computers
On the server PC, open PowerShell and run:

```powershell
ipconfig
```

Find its IPv4 Address (for example `192.168.1.25`). On another computer connected to the same office network, open:

```text
http://192.168.1.25:8000
```

Replace the example IP with the server PC's actual IPv4 address. If Windows Firewall asks, allow access only on **Private networks**. Do not enable public network access. Give staff individual logins; create each with the `create-user` command.

## Starting and stopping

Start: `docker compose up -d`

Stop: `docker compose down`

Stop without deleting data. **Do not** use `docker compose down -v` unless you intentionally want to delete the database and uploaded files.

## Backup reminder

Back up the PostgreSQL database and the `uploaded_documents` Docker volume together. A database-only backup will not include the uploaded files. Store backups encrypted and somewhere separate from the server PC.

## Limitations / next improvements

- Export is CSV (opens in Excel); native `.xlsx` export can be added.
- No bulk import, audit log, per-user role permissions, password reset page or document preview yet.
- This starter is suitable for evaluation on a private LAN. Have an IT professional review and harden it before storing real Aadhaar or other sensitive identity documents.
