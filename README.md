# SafeReach – Disaster Assistance PWA (Flask + SQLite)

## Run
    pip install flask
    python app.py          # http://localhost:5000
Admin: /admin  (password `admin123`; set env ADMIN_PASSWORD, SECRET_KEY before demo)

## Test on phone (same Wi-Fi)
Open http://<your-PC-IP>:5000. Service workers need HTTPS except on localhost,
so for the install/offline demo deploy (PythonAnywhere / Render) or use `ngrok http 5000`.
