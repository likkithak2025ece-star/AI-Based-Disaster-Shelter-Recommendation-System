import os, sqlite3
from datetime import datetime
from functools import wraps
from flask import (Flask, render_template, request, jsonify, redirect,
                   url_for, g, session, flash, send_from_directory)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-change-me")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")  # change before demo/deploy
import tempfile

def pick_db_path():
    base = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(base, "data"),
        os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "SafeReach"),
    ]
    for folder in candidates:
        try:
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, "safereach_data.db")
            sqlite3.connect(path).close()
            return path
        except (OSError, sqlite3.Error):
            continue
    raise RuntimeError("No writable location found for the database")

DB = pick_db_path()
print("Using database:", DB)

SCHEMA = """
CREATE TABLE IF NOT EXISTS shelters(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, address TEXT, phone TEXT,
  lat REAL, lng REAL, capacity INTEGER NOT NULL, occupied INTEGER NOT NULL DEFAULT 0,
  facilities TEXT, status TEXT DEFAULT 'Open', updated_at TEXT);
CREATE TABLE IF NOT EXISTS volunteers(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, phone TEXT NOT NULL,
  vol_type TEXT NOT NULL, skills TEXT, qualification TEXT, area TEXT,
  verified INTEGER DEFAULT 0, created_at TEXT);
CREATE TABLE IF NOT EXISTS help_requests(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, phone TEXT NOT NULL,
  people INTEGER DEFAULT 1, types TEXT NOT NULL, details TEXT, location_text TEXT,
  lat REAL, lng REAL, priority TEXT DEFAULT 'normal', status TEXT DEFAULT 'Received',
  volunteer_id INTEGER, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS shelter_updates(
  id INTEGER PRIMARY KEY AUTOINCREMENT, shelter_id INTEGER, old_occupied INTEGER,
  new_occupied INTEGER, changed_at TEXT);
"""

def now(): return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(e=None):
    db = g.pop("db", None)
    if db: db.close()

def init_db():
    db = sqlite3.connect(DB)
    db.executescript(SCHEMA)      # creates empty tables if missing; no demo data
    db.commit(); db.close()

def admin_required(f):
    @wraps(f)
    def w(*a, **k):
        if not session.get("admin"):
            return redirect(url_for("admin_login"))
        return f(*a, **k)
    return w

def to_int(v, default=0):
    try: return int(v)
    except (TypeError, ValueError): return default

def to_float(v):
    try: return float(v)
    except (TypeError, ValueError): return None

# ---------- PWA ----------
@app.route("/sw.js")
def sw():
    r = send_from_directory("static", "sw.js")
    r.headers["Service-Worker-Allowed"] = "/"
    r.headers["Cache-Control"] = "no-cache"
    return r

# ---------- Pages ----------
@app.route("/")
def index():
    db = get_db()
    stats = {
        "shelters": db.execute("SELECT COUNT(*) FROM shelters").fetchone()[0],
        "spaces": db.execute("SELECT COALESCE(SUM(MAX(capacity-occupied,0)),0) FROM shelters").fetchone()[0],
        "volunteers": db.execute("SELECT COUNT(*) FROM volunteers").fetchone()[0],
        "pending": db.execute("SELECT COUNT(*) FROM help_requests WHERE status != 'Resolved'").fetchone()[0],
    }
    recent = []
    for r in db.execute("SELECT * FROM shelters ORDER BY id DESC LIMIT 5").fetchall():
        d = dict(r); d["available"] = max(d["capacity"] - d["occupied"], 0)
        d["state"] = "full" if d["available"] == 0 else ("low" if d["available"] / d["capacity"] < .2 else "ok")
        recent.append(d)
    return render_template("index.html", stats=stats, recent=recent)

@app.route("/map")
def map_page(): return render_template("map.html")
@app.route("/help")
def help_page(): return render_template("help.html")
@app.route("/shelters")
def shelters_page(): return render_template("shelters.html")
@app.route("/shelter/register")
def shelter_register(): return render_template("shelter_register.html")
@app.route("/volunteer")
def volunteer_page(): return render_template("volunteer.html")
@app.route("/firstaid")
def firstaid(): return render_template("firstaid.html")
@app.route("/track")
def track(): return render_template("track.html")

# ---------- Shelter API ----------
@app.route("/api/shelters")
def api_shelters():
    rows = get_db().execute("SELECT * FROM shelters ORDER BY name").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["available"] = max(d["capacity"] - d["occupied"], 0)   # Available = Total - Occupied
        if d["available"] == 0: d["status"] = "Full"
        out.append(d)
    return jsonify(shelters=out, server_time=now())

@app.route("/api/shelters", methods=["POST"])
def api_shelter_add():
    f = request.form
    name, cap = f.get("name", "").strip(), to_int(f.get("capacity"))
    if not name or cap <= 0:
        return "Name and a capacity above 0 are required", 400
    occ = min(max(to_int(f.get("occupied")), 0), cap)
    db = get_db()
    db.execute("INSERT INTO shelters(name,address,phone,lat,lng,capacity,occupied,facilities,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
               (name, f.get("address"), f.get("phone"), to_float(f.get("lat")), to_float(f.get("lng")),
                cap, occ, f.get("facilities"), now()))
    db.commit()
    return redirect(url_for("shelters_page"))

# ---------- Help request API ----------
@app.route("/api/help", methods=["POST"])
def api_help():
    d = request.get_json(silent=True) or {}
    types = [t for t in d.get("types", []) if t in
             ("food", "water", "medicine", "medical", "rescue", "transport", "shelter")]
    name, phone = (d.get("name") or "").strip(), (d.get("phone") or "").strip()
    loc, lat, lng = (d.get("location_text") or "").strip(), to_float(d.get("lat")), to_float(d.get("lng"))
    if not (name and phone and types and (loc or lat is not None)):
        return jsonify(error="Name, phone, need type and a location are required"), 400
    priority = "HIGH" if ("rescue" in types or "medical" in types) else "normal"
    db = get_db()
    cur = db.execute("INSERT INTO help_requests(name,phone,people,types,details,location_text,lat,lng,priority,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                     (name, phone, max(to_int(d.get("people"), 1), 1), ",".join(types), d.get("details"),
                      loc, lat, lng, priority, now(), now()))
    db.commit()
    return jsonify(id=cur.lastrowid, priority=priority)

@app.route("/api/help/<int:rid>")
def api_help_status(rid):
    r = get_db().execute("""SELECT h.id,h.status,h.types,h.updated_at,v.name AS vname,v.phone AS vphone
        FROM help_requests h LEFT JOIN volunteers v ON v.id=h.volunteer_id WHERE h.id=?""", (rid,)).fetchone()
    if not r: return jsonify(error="Not found"), 404
    return jsonify(dict(r))

# ---------- Volunteers ----------
@app.route("/volunteer", methods=["POST"])
def volunteer_post():
    f = request.form
    name, phone = f.get("name", "").strip(), f.get("phone", "").strip()
    vtype = f.get("vol_type") if f.get("vol_type") in ("community", "trained") else "community"
    if not name or not phone:
        flash("Name and phone are required"); return redirect(url_for("volunteer_page"))
    if vtype == "trained" and not f.get("qualification", "").strip():
        flash("Trained volunteers must describe their qualification"); return redirect(url_for("volunteer_page"))
    db = get_db()
    db.execute("INSERT INTO volunteers(name,phone,vol_type,skills,qualification,area,verified,created_at) VALUES(?,?,?,?,?,?,?,?)",
               (name, phone, vtype, ", ".join(f.getlist("skills")), f.get("qualification"), f.get("area"),
                1 if vtype == "community" else 0, now()))   # community auto-ok; trained needs admin verification
    db.commit()
    return render_template("volunteer_done.html", vtype=vtype)

# ---------- Admin ----------
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        if request.form.get("password") == ADMIN_PASSWORD:
            session["admin"] = True; return redirect(url_for("admin"))
        flash("Wrong password")
    return render_template("admin_login.html")

@app.route("/admin/logout")
def admin_logout():
    session.clear(); return redirect(url_for("index"))

@app.route("/admin")
@admin_required
def admin():
    db = get_db()
    reqs = db.execute("""SELECT h.*, v.name AS vname FROM help_requests h LEFT JOIN volunteers v ON v.id=h.volunteer_id
        ORDER BY CASE h.status WHEN 'Resolved' THEN 1 ELSE 0 END, CASE h.priority WHEN 'HIGH' THEN 0 ELSE 1 END, h.id DESC""").fetchall()
    vols = db.execute("SELECT * FROM volunteers ORDER BY verified, id DESC").fetchall()
    shs = db.execute("SELECT * FROM shelters ORDER BY name").fetchall()
    return render_template("admin.html", reqs=reqs, vols=vols, shs=shs)

@app.route("/admin/assign", methods=["POST"])
@admin_required
def admin_assign():
    db = get_db()
    req = db.execute("SELECT * FROM help_requests WHERE id=?", (request.form.get("request_id"),)).fetchone()
    vol = db.execute("SELECT * FROM volunteers WHERE id=?", (request.form.get("volunteer_id"),)).fetchone()
    if not req or not vol:
        flash("Request or volunteer not found"); return redirect(url_for("admin"))
    needs_trained = any(t in ("medical", "rescue") for t in req["types"].split(","))
    if needs_trained and not (vol["vol_type"] == "trained" and vol["verified"]):
        flash("SAFETY RULE: medical/rescue requests need a VERIFIED trained volunteer.")
        return redirect(url_for("admin"))
    db.execute("UPDATE help_requests SET volunteer_id=?, status='Volunteer assigned', updated_at=? WHERE id=?",
               (vol["id"], now(), req["id"]))
    db.commit(); flash("Volunteer assigned"); return redirect(url_for("admin"))

@app.route("/admin/status", methods=["POST"])
@admin_required
def admin_status():
    st = request.form.get("status")
    if st in ("Received", "Volunteer assigned", "On the way", "Resolved"):
        db = get_db()
        db.execute("UPDATE help_requests SET status=?, updated_at=? WHERE id=?", (st, now(), request.form.get("request_id")))
        db.commit()
    return redirect(url_for("admin"))

@app.route("/admin/verify", methods=["POST"])
@admin_required
def admin_verify():
    db = get_db()
    db.execute("UPDATE volunteers SET verified=1 WHERE id=?", (request.form.get("volunteer_id"),))
    db.commit(); return redirect(url_for("admin"))

@app.route("/admin/occupancy", methods=["POST"])
@admin_required
def admin_occupancy():
    db = get_db()
    s = db.execute("SELECT * FROM shelters WHERE id=?", (request.form.get("shelter_id"),)).fetchone()
    if s:
        new = min(max(to_int(request.form.get("occupied")), 0), s["capacity"])
        db.execute("INSERT INTO shelter_updates(shelter_id,old_occupied,new_occupied,changed_at) VALUES(?,?,?,?)",
                   (s["id"], s["occupied"], new, now()))
        db.execute("UPDATE shelters SET occupied=?, updated_at=? WHERE id=?", (new, now(), s["id"]))
        db.commit(); flash("Occupancy updated")
    return redirect(url_for("admin"))

init_db()
if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=5000, debug=True)