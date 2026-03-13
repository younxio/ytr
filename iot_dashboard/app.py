import json, secrets, queue, threading
from datetime import datetime
from functools import wraps
from typing import Any, Optional
from flask import (Flask, render_template, request, jsonify,
                   redirect, url_for, Response, stream_with_context,
                   session,)
from werkzeug.security import generate_password_hash, check_password_hash
from database import get_conn, init_db, cleanup_old_readings

app = Flask(__name__)
app.secret_key = "iot-hub-secret-change-in-production-2024"

_sse_listeners: dict[str, list[queue.Queue[str]]] = {}
_sse_lock = threading.Lock()

# ── Auth helpers ───────────────────────────────────────
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login", next=request.url))
        return f(*args, **kwargs)
    return decorated

def current_user():
    if "user_id" not in session:
        return None
    conn = get_conn()
    u = conn.execute("SELECT id, username, email, api_key FROM users WHERE id=?",
                     (session["user_id"],)).fetchone()
    conn.close()
    return dict(u) if u else None

def owns_project(project_id: Optional[str]) -> bool:
    """Returns True if logged-in user owns the project (or project has no owner)."""
    conn = get_conn()
    p = conn.execute("SELECT user_id FROM projects WHERE id=?", (project_id,)).fetchone()
    conn.close()
    if not p:
        return False
    if p["user_id"] is None:
        return True  # legacy unowned project
    return p["user_id"] == session.get("user_id")

def get_user_first_project() -> Optional[str]:
    """Returns the first project ID for the logged-in user, or None if they have no projects."""
    if "user_id" not in session:
        return None
    conn = get_conn()
    project = conn.execute(
        "SELECT id FROM projects WHERE user_id=? ORDER BY created_at ASC LIMIT 1",
        (session["user_id"],)
    ).fetchone()
    conn.close()
    return project["id"] if project else None

# ── SSE ───────────────────────────────────────────────
def _broadcast(project_id: Optional[str], data: Any) -> None:
    with _sse_lock:
        listeners = _sse_listeners.get(project_id, [])
        dead = []
        for q in listeners:
            try: q.put_nowait(data)
            except queue.Full: dead.append(q)
        for q in dead: listeners.remove(q)

# ── Auth routes ────────────────────────────────────────
@app.route("/register", methods=["GET","POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("index"))
    error = None
    if request.method == "POST":
        username = request.form.get("username","").strip()
        email    = request.form.get("email","").strip().lower()
        password = request.form.get("password","")
        confirm  = request.form.get("confirm","")
        if not username or not email or not password:
            error = "All fields are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        elif password != confirm:
            error = "Passwords do not match."
        else:
            conn = get_conn()
            existing = conn.execute(
                "SELECT id FROM users WHERE username=? OR email=?", (username, email)
            ).fetchone()
            if existing:
                error = "Username or email already taken."
            else:
                pw_hash = generate_password_hash(password)
                api_key = secrets.token_hex(16)
                conn.execute(
                    "INSERT INTO users (username, email, password_hash, api_key) VALUES (?,?,?,?)",
                    (username, email, pw_hash, api_key)
                )
                conn.commit()
                user = conn.execute("SELECT id, api_key FROM users WHERE username=?", (username,)).fetchone()
                session["user_id"] = user["id"]
                session["username"] = username
                session["api_key"] = user["api_key"]
                conn.close()
                # Redirect to user's first project dashboard, or index if none
                first_project = get_user_first_project()
                if first_project:
                    return redirect(url_for("dashboard", project_id=first_project))
                return redirect(url_for("index"))
            conn.close()
    return render_template("register.html", error=error)

@app.route("/login", methods=["GET","POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("index"))
    error = None
    if request.method == "POST":
        identifier = request.form.get("identifier","").strip()
        password   = request.form.get("password","")
        conn = get_conn()
        user = conn.execute(
            "SELECT * FROM users WHERE username=? OR email=?", (identifier, identifier)
        ).fetchone()
        conn.close()
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"]  = user["id"]
            session["username"] = user["username"]
            session["api_key"]  = user.get("api_key", "")
            next_url = request.args.get("next")
            # Redirect to user's first project dashboard, or index if none
            if not next_url:
                first_project = get_user_first_project()
                if first_project:
                    next_url = url_for("dashboard", project_id=first_project)
                else:
                    next_url = url_for("index")
            return redirect(next_url)
        else:
            error = "Invalid username/email or password."
    return render_template("login.html", error=error)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

# ── Pages ──────────────────────────────────────────────
@app.route("/")
@login_required
def index():
    import datetime
    conn = get_conn()
    projects = conn.execute(
        "SELECT id, name, created_at, last_seen FROM projects WHERE user_id=? ORDER BY created_at DESC",
        (session["user_id"])
    ).fetchall()
    
    # Calculate online status for each project
    project_list = []
    for p in projects:
        proj = dict(p)
        last_seen = proj.get("last_seen")
        is_online = False
        if last_seen:
            try:
                last_seen_dt = datetime.datetime.fromisoformat(last_seen.replace('Z', '+00:00'))
                now_dt = datetime.datetime.now(datetime.timezone.utc)
                diff_seconds = (now_dt - last_seen_dt).total_seconds()
                is_online = diff_seconds < 300  # 5 minutes
            except:
                is_online = False
        proj["is_online"] = is_online
        project_list.append(proj)
    
    conn.close()
    return render_template("index.html", projects=project_list, user=current_user())

@app.route("/project/new", methods=["POST"])
@login_required
def new_project():
    name = request.form.get("name","").strip()
    pid  = request.form.get("project_id","").strip().upper()
    if not name or not pid:
        return redirect(url_for("index"))
    pid = "".join(c for c in pid if c.isalnum() or c in "-_")[:20]
    api_key = secrets.token_hex(16)
    conn = get_conn()
    existing = conn.execute("SELECT id FROM projects WHERE id=?", (pid,)).fetchone()
    if existing:
        conn.close()
        return redirect(url_for("index"))
    conn.execute(
        "INSERT INTO projects (id, name, user_id, api_key) VALUES (?,?,?,?)",
        (pid, name, session["user_id"], api_key)
    )
    conn.commit()
    conn.close()
    return redirect(url_for("dashboard", project_id=pid))

@app.route("/project/<project_id>/delete", methods=["POST"])
@login_required
def delete_project(project_id: str):
    if not owns_project(project_id):
        return jsonify({"error": "Forbidden"}), 403
    conn = get_conn()
    conn.execute("DELETE FROM project_components WHERE project_id=?", (project_id,))
    conn.execute("DELETE FROM readings WHERE project_id=?", (project_id,))
    conn.execute("DELETE FROM commands WHERE project_id=?", (project_id,))
    conn.execute("DELETE FROM projects WHERE id=?", (project_id,))
    conn.commit()
    conn.close()
    return redirect(url_for("index"))

@app.route("/project/<project_id>/rename", methods=["POST"])
@login_required
def rename_project(project_id: str):
    if not owns_project(project_id):
        return jsonify({"error": "Forbidden"}), 403
    name = request.json.get("name","").strip()
    if not name:
        return jsonify({"error": "Name required"}), 400
    conn = get_conn()
    conn.execute("UPDATE projects SET name=? WHERE id=?", (name, project_id))
    conn.commit()
    conn.close()
    return jsonify({"status": "ok", "name": name})

@app.route("/project/<project_id>/settings")
@login_required
def project_settings(project_id: str):
    """Show project settings page."""
    if not owns_project(project_id):
        return redirect(url_for("index"))
    conn = get_conn()
    project = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not project:
        conn.close()
        return redirect(url_for("index"))
    conn.close()
    return render_template("settings.html", project=dict(project), user=current_user())

@app.route("/dashboard/<project_id>")
@login_required
def dashboard(project_id: str):
    if not owns_project(project_id):
        return redirect(url_for("index"))
    conn = get_conn()
    project = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not project:
        conn.close()
        return redirect(url_for("index"))
    pc = conn.execute("""
        SELECT pc.id, pc.component_id, pc.custom_name, pc.position,
               pc.alert_min, pc.alert_max,
               c.name, c.category, c.unit, c.color, c.control_type,
               c.min_val, c.max_val, c.description
        FROM project_components pc
        JOIN components c ON c.id = pc.component_id
        WHERE pc.project_id=?
        ORDER BY pc.position, pc.added_at
    """, (project_id,)).fetchall()
    readings = {}
    for row in pc:
        r = conn.execute("""
            SELECT value, recorded_at FROM readings
            WHERE project_id=? AND component_id=?
            ORDER BY recorded_at DESC LIMIT 1
        """, (project_id, row["component_id"])).fetchone()
        readings[row["component_id"]] = dict(r) if r else {"value":"—","recorded_at":""}
    conn.close()
    return render_template("dashboard.html",
        project=dict(project),
        components=[dict(r) for r in pc],
        readings=readings,
        user=current_user())

@app.route("/library")
@login_required
def library():
    conn = get_conn()
    components = conn.execute("SELECT * FROM components ORDER BY name").fetchall()
    conn.close()
    return render_template("library.html", components=[dict(c) for c in components], user=current_user())

@app.route("/arduino/<project_id>")
@login_required
def arduino_code(project_id: str):
    if not owns_project(project_id):
        return redirect(url_for("index"))
    conn = get_conn()
    project = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    pc = conn.execute("""
        SELECT pc.component_id, pc.custom_name, c.name, c.category, c.unit, c.control_type
        FROM project_components pc JOIN components c ON c.id=pc.component_id
        WHERE pc.project_id=? ORDER BY pc.position
    """, (project_id,)).fetchall()
    conn.close()
    return render_template("arduino.html",
        project=dict(project) if project else {"id":project_id,"name":"","api_key":""},
        components=[dict(r) for r in pc],
        user=current_user())

# ── API: library ───────────────────────────────────────
@app.route("/api/library")
@login_required
def api_library():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM components ORDER BY name").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

# ── API: project components ────────────────────────────
@app.route("/api/project/<project_id>/components", methods=["GET"])
@login_required
def api_get_components(project_id: str):
    conn = get_conn()
    rows = conn.execute("""
        SELECT pc.id, pc.component_id, pc.custom_name, pc.position,
               c.name, c.category, c.unit, c.color, c.control_type,
               c.min_val, c.max_val, c.description
        FROM project_components pc JOIN components c ON c.id=pc.component_id
        WHERE pc.project_id=? ORDER BY pc.position, pc.added_at
    """, (project_id,)).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route("/api/project/<project_id>/components", methods=["POST"])
@login_required
def api_add_component(project_id: str):
    if not owns_project(project_id):
        return jsonify({"error":"Forbidden"}), 403
    cid = (request.json or {}).get("component_id")
    if not cid:
        return jsonify({"error":"component_id required"}), 400
    conn = get_conn()
    try:
        pos = conn.execute("SELECT COUNT(*) FROM project_components WHERE project_id=?", (project_id,)).fetchone()[0]
        conn.execute("INSERT INTO project_components (project_id,component_id,position) VALUES (?,?,?)", (project_id,cid,pos))
        conn.commit()
    except Exception as e:
        conn.close()
        return jsonify({"error":str(e)}), 409
    conn.close()
    return jsonify({"status":"added"})

@app.route("/api/project/<project_id>/components/<component_id>", methods=["DELETE"])
@login_required
def api_remove_component(project_id: str, component_id: str):
    if not owns_project(project_id):
        return jsonify({"error":"Forbidden"}), 403
    conn = get_conn()
    conn.execute("DELETE FROM project_components WHERE project_id=? AND component_id=?", (project_id,component_id))
    conn.commit()
    conn.close()
    return jsonify({"status":"removed"})

@app.route("/api/project/<project_id>/components/<component_id>/rename", methods=["PUT"])
@login_required
def api_rename_component(project_id: str, component_id: str):
    if not owns_project(project_id):
        return jsonify({"error":"Forbidden"}), 403
    name = (request.json or {}).get("name","").strip()
    conn = get_conn()
    conn.execute("UPDATE project_components SET custom_name=? WHERE project_id=? AND component_id=?",
                 (name or None, project_id, component_id))
    conn.commit()
    conn.close()
    return jsonify({"status":"renamed","name":name})

@app.route("/api/project/<project_id>/components/<component_id>/alerts", methods=["PUT"])
@login_required
def api_set_alerts(project_id: str, component_id: str):
    if not owns_project(project_id):
        return jsonify({"error":"Forbidden"}), 403
    data = request.json or {}
    conn = get_conn()
    conn.execute("UPDATE project_components SET alert_min=?, alert_max=? WHERE project_id=? AND component_id=?",
                 (data.get("alert_min"), data.get("alert_max"), project_id, component_id))
    conn.commit()
    conn.close()
    return jsonify({"status":"ok"})

@app.route("/api/project/<project_id>/components/reorder", methods=["POST"])
@login_required
def api_reorder_components(project_id: str):
    """Reorder components - accepts JSON array of component IDs in desired order."""
    if not owns_project(project_id):
        return jsonify({"error":"Forbidden"}), 403
    
    component_ids = request.json.get("component_ids", [])
    if not component_ids:
        return jsonify({"error":"component_ids array required"}), 400
    
    conn = get_conn()
    for idx, cid in enumerate(component_ids):
        conn.execute(
            "UPDATE project_components SET position=? WHERE project_id=? AND component_id=?",
            (idx, project_id, cid)
        )
    conn.commit()
    conn.close()
    return jsonify({"status":"ok"})

# ── API: Arduino heartbeat (API key auth) ────────────
@app.route("/api/heartbeat", methods=["POST"])
def api_heartbeat():
    """Arduino heartbeat - updates last_seen without sending readings."""
    data       = request.json or {}
    project_id = data.get("project_id")
    api_key    = data.get("api_key") or request.headers.get("X-API-Key","")
    
    if not project_id:
        return jsonify({"error":"project_id required"}), 400
    
    conn = get_conn()
    project = conn.execute("SELECT id, api_key FROM projects WHERE id=?", (project_id,)).fetchone()
    if not project:
        conn.close()
        return jsonify({"error":"project not found"}), 404
    
    # Validate API key
    if project["api_key"] and api_key != project["api_key"]:
        conn.close()
        return jsonify({"error":"invalid api_key"}), 401
    
    # Update last_seen on heartbeat
    conn.execute("UPDATE projects SET last_seen=CURRENT_TIMESTAMP WHERE id=?", (project_id,))
    conn.commit()
    conn.close()
    return jsonify({"status":"ok"})

# ── API: Get project last_seen ──────────────────────────
@app.route("/api/project/<project_id>/status")
@login_required
def api_project_status(project_id: str):
    """Get project status including last_seen for online/offline indicator."""
    if not owns_project(project_id):
        return jsonify({"error":"Forbidden"}), 403
    
    conn = get_conn()
    project = conn.execute("SELECT id, name, last_seen, api_key FROM projects WHERE id=?", (project_id,)).fetchone()
    conn.close()
    
    if not project:
        return jsonify({"error":"Project not found"}), 404
    
    import datetime
    last_seen = project["last_seen"]
    is_online = False
    
    if last_seen:
        # Parse last_seen and compare with current time
        try:
            last_seen_dt = datetime.datetime.fromisoformat(last_seen.replace('Z', '+00:00'))
            now_dt = datetime.datetime.now(datetime.timezone.utc)
            diff_seconds = (now_dt - last_seen_dt).total_seconds()
            is_online = diff_seconds < 300  # 5 minutes
        except:
            is_online = False
    
    return jsonify({
        "project_id": project["id"],
        "name": project["name"],
        "last_seen": last_seen,
        "is_online": is_online,
        "api_key": project["api_key"]
    })

# ── API: Arduino data ingestion (API key auth) ─────────
@app.route("/api/data", methods=["POST"])
def api_post_data():
    data       = request.json or {}
    project_id = data.get("project_id")
    api_key    = data.get("api_key") or request.headers.get("X-API-Key","")
    readings   = data.get("readings", [])
    if not project_id:
        return jsonify({"error":"project_id required"}), 400
    conn = get_conn()
    project = conn.execute("SELECT id, api_key FROM projects WHERE id=?", (project_id,)).fetchone()
    if not project:
        conn.close()
        return jsonify({"error":"project not found"}), 404
    # Validate API key (allow empty key for legacy projects)
    if project["api_key"] and api_key != project["api_key"]:
        conn.close()
        return jsonify({"error":"invalid api_key"}), 401
    # Update last_seen
    conn.execute("UPDATE projects SET last_seen=CURRENT_TIMESTAMP WHERE id=?", (project_id,))
    broadcast_payload = {"type":"readings","data":[]}
    alerts_created = []
    for r in readings:
        cid = r.get("component_id"); val = str(r.get("value",""))
        if cid and val:
            conn.execute("INSERT INTO readings (project_id,component_id,value) VALUES (?,?,?)",
                         (project_id, cid, val))
            broadcast_payload["data"].append({"component_id":cid,"value":val,
                                              "recorded_at":datetime.now().isoformat()})
            
            # Check thresholds and create alerts
            try:
                numeric_val = float(val)
                # Get threshold for this component
                threshold = conn.execute(
                    "SELECT min_value, max_value, alert_enabled FROM thresholds WHERE component_id=?",
                    (cid,)
                ).fetchone()
                
                if threshold and threshold["alert_enabled"]:
                    alert_type = None
                    threshold_val = None
                    
                    # Check min threshold
                    if threshold["min_value"] is not None and numeric_val < threshold["min_value"]:
                        alert_type = "min"
                        threshold_val = threshold["min_value"]
                    # Check max threshold
                    elif threshold["max_value"] is not None and numeric_val > threshold["max_value"]:
                        alert_type = "max"
                        threshold_val = threshold["max_value"]
                    
                    # Create alert if threshold exceeded
                    if alert_type:
                        conn.execute("""
                            INSERT INTO alerts (component_id, project_id, reading_value, threshold_type, threshold_value)
                            VALUES (?, ?, ?, ?, ?)
                        """, (cid, project_id, numeric_val, alert_type, threshold_val))
                        alerts_created.append({
                            "component_id": cid,
                            "reading_value": numeric_val,
                            "threshold_type": alert_type,
                            "threshold_value": threshold_val
                        })
            except (ValueError, TypeError):
                # Skip threshold check for non-numeric values
                pass
    conn.commit()
    cmds = conn.execute("""
        SELECT id, component_id, action, value FROM commands
        WHERE project_id=? AND status='pending' ORDER BY created_at
    """, (project_id,)).fetchall()
    cmd_list = [dict(c) for c in cmds]
    if cmd_list:
        ids = [c["id"] for c in cmd_list]
        conn.execute("UPDATE commands SET status='sent' WHERE id IN ({})".format(",".join("?"*len(ids))), ids)
        conn.commit()
    conn.close()
    _broadcast(project_id, broadcast_payload)
    return jsonify({"status":"ok","commands":cmd_list,"alerts":alerts_created})

# ── API: control ───────────────────────────────────────
@app.route("/api/control", methods=["POST"])
@login_required
def api_control():
    data = request.json or {}
    project_id = data.get("project_id"); cid = data.get("component_id")
    action = data.get("action"); value = data.get("value","")
    if not all([project_id, cid, action]):
        return jsonify({"error":"project_id, component_id, action required"}), 400
    if not owns_project(project_id):
        return jsonify({"error":"Forbidden"}), 403
    conn = get_conn()
    conn.execute("INSERT INTO commands (project_id,component_id,action,value) VALUES (?,?,?,?)",
                 (project_id, cid, action, str(value)))
    conn.commit()
    conn.close()
    _broadcast(project_id, {"type":"command","component_id":cid,"action":action,"value":str(value)})
    return jsonify({"status":"queued"})

@app.route("/api/commands/<project_id>")
def api_get_commands(project_id: str):
    conn = get_conn()
    cmds = conn.execute("""
        SELECT id, component_id, action, value FROM commands
        WHERE project_id=? AND status='pending' ORDER BY created_at
    """, (project_id,)).fetchall()
    cmd_list = [dict(c) for c in cmds]
    if cmd_list:
        ids = [c["id"] for c in cmd_list]
        conn.execute("UPDATE commands SET status='sent' WHERE id IN ({})".format(",".join("?"*len(ids))), ids)
        conn.commit()
    conn.close()
    return jsonify(cmd_list)

@app.route("/api/history/<project_id>/<component_id>")
@login_required
def api_history(project_id: str, component_id: str):
    limit = request.args.get("limit", 50, type=int)
    conn = get_conn()
    rows = conn.execute("""
        SELECT value, recorded_at FROM readings
        WHERE project_id=? AND component_id=?
        ORDER BY recorded_at DESC LIMIT ?
    """, (project_id, component_id, limit)).fetchall()
    conn.close()
    return jsonify([{"value":r["value"],"t":r["recorded_at"]} for r in reversed(rows)])

@app.route("/api/export/<project_id>/<component_id>")
@login_required
def api_export(project_id: str, component_id: str):
    if not owns_project(project_id):
        return jsonify({"error":"Forbidden"}), 403
    conn = get_conn()
    rows = conn.execute("""
        SELECT value, recorded_at FROM readings
        WHERE project_id=? AND component_id=?
        ORDER BY recorded_at
    """, (project_id, component_id)).fetchall()
    conn.close()
    lines = ["timestamp,value"] + [f"{r['recorded_at']},{r['value']}" for r in rows]
    return Response("\n".join(lines), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={project_id}_{component_id}.csv"})

# ── API: Full project export (CSV/JSON) ─────────────────
@app.route("/project/<project_id>/export")
@login_required
def export_project(project_id: str):
    if not owns_project(project_id):
        return jsonify({"error":"Forbidden"}), 403
    fmt = request.args.get("format", "json").lower()
    if fmt not in ("csv", "json"):
        return jsonify({"error":"Invalid format. Use csv or json"}), 400
    
    conn = get_conn()
    # Get all readings for the project with component info
    rows = conn.execute("""
        SELECT r.recorded_at, r.component_id, r.value, c.name as component_name, c.unit
        FROM readings r
        JOIN components c ON c.id = r.component_id
        WHERE r.project_id = ?
        ORDER BY r.recorded_at
    """, (project_id,)).fetchall()
    
    if fmt == "json":
        data = [{
            "timestamp": r["recorded_at"],
            "component": r["component_name"],
            "component_id": r["component_id"],
            "value": r["value"],
            "unit": r["unit"]
        } for r in rows]
        conn.close()
        return jsonify(data)
    else:
        # CSV format
        lines = ["timestamp,component,component_id,value,unit"]
        for r in rows:
            lines.append(f"{r['recorded_at']},{r['component_name']},{r['component_id']},{r['value']},{r['unit']}")
        conn.close()
        return Response("\n".join(lines), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename={project_id}_export.csv"})

# ── API: Threshold management ───────────────────────────
@app.route("/project/<project_id>/component/<component_id>/threshold", methods=["POST"])
@login_required
def set_threshold(project_id: str, component_id: str):
    """Set or update threshold for a component in a project."""
    if not owns_project(project_id):
        return jsonify({"error":"Forbidden"}), 403
    
    data = request.json or {}
    min_value = data.get("min_value")
    max_value = data.get("max_value")
    alert_enabled = data.get("alert_enabled", True)
    
    conn = get_conn()
    # Check if threshold exists for this component
    existing = conn.execute(
        "SELECT id FROM thresholds WHERE component_id=?",
        (component_id,)
    ).fetchone()
    
    if existing:
        conn.execute("""
            UPDATE thresholds 
            SET min_value=?, max_value=?, alert_enabled=?
            WHERE component_id=?
        """, (min_value, max_value, 1 if alert_enabled else 0, component_id))
    else:
        conn.execute("""
            INSERT INTO thresholds (component_id, min_value, max_value, alert_enabled)
            VALUES (?, ?, ?, ?)
        """, (component_id, min_value, max_value, 1 if alert_enabled else 0))
    
    conn.commit()
    conn.close()
    return jsonify({"status": "ok", "min_value": min_value, "max_value": max_value, "alert_enabled": alert_enabled})

@app.route("/project/<project_id>/component/<component_id>/threshold", methods=["GET"])
@login_required
def get_threshold(project_id: str, component_id: str):
    """Get threshold for a component."""
    if not owns_project(project_id):
        return jsonify({"error":"Forbidden"}), 403
    
    conn = get_conn()
    row = conn.execute("""
        SELECT id, component_id, min_value, max_value, alert_enabled, created_at
        FROM thresholds WHERE component_id=?
    """, (component_id,)).fetchone()
    conn.close()
    
    if row:
        return jsonify({
            "id": row["id"],
            "component_id": row["component_id"],
            "min_value": row["min_value"],
            "max_value": row["max_value"],
            "alert_enabled": bool(row["alert_enabled"]),
            "created_at": row["created_at"]
        })
    return jsonify({"error": "No threshold configured"}), 404

# ── API: Alerts ─────────────────────────────────────────
@app.route("/project/<project_id>/alerts")
@login_required
def get_alerts(project_id: str):
    """Get all alerts for a project."""
    if not owns_project(project_id):
        return jsonify({"error":"Forbidden"}), 403
    
    conn = get_conn()
    rows = conn.execute("""
        SELECT a.id, a.component_id, a.project_id, a.reading_value, 
               a.threshold_type, a.threshold_value, a.created_at, a.acknowledged,
               c.name as component_name
        FROM alerts a
        JOIN components c ON c.id = a.component_id
        WHERE a.project_id = ?
        ORDER BY a.created_at DESC
        LIMIT 100
    """, (project_id,)).fetchall()
    conn.close()
    
    return jsonify([{
        "id": r["id"],
        "component_id": r["component_id"],
        "component_name": r["component_name"],
        "reading_value": r["reading_value"],
        "threshold_type": r["threshold_type"],
        "threshold_value": r["threshold_value"],
        "created_at": r["created_at"],
        "acknowledged": bool(r["acknowledged"])
    } for r in rows])

@app.route("/project/<project_id>/alerts/<alert_id>/acknowledge", methods=["POST"])
@login_required
def acknowledge_alert(project_id: str, alert_id: str):
    """Acknowledge an alert."""
    if not owns_project(project_id):
        return jsonify({"error":"Forbidden"}), 403
    
    conn = get_conn()
    conn.execute("UPDATE alerts SET acknowledged=1 WHERE id=? AND project_id=?", (alert_id, project_id))
    conn.commit()
    conn.close()
    return jsonify({"status": "ok"})

# ── API: Data retention settings ─────────────────────────
@app.route("/api/settings/retention", methods=["GET"])
@login_required
def get_retention_settings():
    """Get current data retention settings."""
    conn = get_conn()
    setting = conn.execute("SELECT value FROM settings WHERE key='data_retention_days'").fetchone()
    conn.close()
    days = int(setting["value"]) if setting else 30
    return jsonify({"data_retention_days": days})

@app.route("/api/settings/retention", methods=["POST"])
@login_required
def set_retention_settings():
    """Update data retention settings."""
    data = request.json or {}
    days = data.get("data_retention_days")
    
    if days is None or not isinstance(days, int) or days < 1:
        return jsonify({"error": "data_retention_days must be a positive integer"}), 400
    
    conn = get_conn()
    conn.execute("UPDATE settings SET value=?, updated_at=CURRENT_TIMESTAMP WHERE key='data_retention_days'", (str(days),))
    conn.commit()
    conn.close()
    return jsonify({"status": "ok", "data_retention_days": days})

@app.route("/api/settings/cleanup", methods=["POST"])
@login_required
def manual_cleanup():
    """Manually trigger data cleanup."""
    try:
        deleted = cleanup_old_readings()
        return jsonify({"status": "ok", "deleted_count": deleted})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ── SSE ───────────────────────────────────────────────
@app.route("/api/stream/<project_id>")
@login_required
def sse_stream(project_id: str):
    q: queue.Queue[str] = queue.Queue(maxsize=50)
    with _sse_lock:
        _sse_listeners.setdefault(project_id, []).append(q)
    @stream_with_context
    def generate():
        yield "data: {}\n\n"
        while True:
            try:
                payload = q.get(timeout=25)
                yield f"data: {json.dumps(payload)}\n\n"
            except queue.Empty:
                yield ": ping\n\n"
            except GeneratorExit:
                break
        with _sse_lock:
            ls = _sse_listeners.get(project_id, [])
            if q in ls: ls.remove(q)
    return Response(generate(), mimetype="text/event-stream",
                    headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})

if __name__ == "__main__":
    init_db()
    # Run cleanup on startup
    try:
        cleanup_old_readings()
    except Exception as e:
        print(f"Startup cleanup error: {e}")
    app.run(debug=True, host="0.0.0.0", port=5000, threaded=True)
