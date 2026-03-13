import sqlite3, os, secrets

DB_PATH = os.path.join(os.path.dirname(__file__), 'iot_dashboard.db')

# Data retention settings (configurable)
DATA_RETENTION_DAYS = 30  # Default: keep readings for 30 days

COMPONENT_LIBRARY = [
    ("accelerometer_mpu6050","Accelerometer (MPU-6050)","sensor","m/s²","#6366f1","readonly",0,0,"Measures acceleration on X, Y, Z axes"),
    ("air_quality_mq135","Air Quality Sensor (MQ-135)","sensor","ppm","#f59e0b","readonly",0,1000,"Detects harmful gases: NH3, NOx, alcohol, benzene"),
    ("barometric_bmp280","Barometric Pressure (BMP280)","sensor","hPa","#06b6d4","readonly",300,1100,"Measures atmospheric pressure and altitude"),
    ("buzzer","Buzzer","actuator","","#ef4444","toggle",0,1,"Active/passive buzzer for alerts and tones"),
    ("co2_mhz19","CO2 Sensor (MH-Z19)","sensor","ppm","#84cc16","readonly",400,5000,"NDIR CO2 concentration measurement"),
    ("color_tcs3200","Color Sensor (TCS3200)","sensor","RGB","#a855f7","readonly",0,255,"Detects color using RGB light frequency"),
    ("current_acs712","Current Sensor (ACS712)","sensor","A","#f97316","readonly",0,30,"Measures AC/DC current up to 30A"),
    ("dc_motor","DC Motor","actuator","%","#64748b","slider",0,100,"DC motor speed control via PWM"),
    ("dht11","DHT11 Temp & Humidity","sensor","C/%","#3b82f6","readonly",0,50,"Basic temperature and humidity sensor"),
    ("dht22","DHT22 Temp & Humidity","sensor","C/%","#2563eb","readonly",-40,80,"Precise temperature and humidity sensor"),
    ("distance_hcsr04","Distance Sensor (HC-SR04)","sensor","cm","#10b981","readonly",2,400,"Ultrasonic distance measurement 2-400cm"),
    ("ds18b20","Temperature Sensor (DS18B20)","sensor","C","#f43f5e","readonly",-55,125,"Waterproof 1-Wire temperature sensor"),
    ("dust_gp2y","Dust Sensor (GP2Y1010)","sensor","ug/m3","#a3a3a3","readonly",0,500,"Optical particle sensor for air quality"),
    ("fan_module","Fan Module","actuator","%","#0ea5e9","slider",0,100,"Cooling fan with speed control via PWM"),
    ("flame_sensor","Flame Sensor","sensor","","#dc2626","readonly",0,1,"IR-based flame / fire detection"),
    ("flow_yfs201","Flow Sensor (YF-S201)","sensor","L/min","#22d3ee","readonly",1,30,"Water flow rate measurement"),
    ("gas_mq2","Gas Sensor (MQ-2)","sensor","ppm","#fbbf24","readonly",200,10000,"LPG, smoke, alcohol, propane detection"),
    ("gps_neo6m","GPS Module (NEO-6M)","sensor","deg","#4ade80","readonly",0,0,"Latitude/longitude satellite positioning"),
    ("gyroscope_mpu6050","Gyroscope (MPU-6050)","sensor","deg/s","#818cf8","readonly",-250,250,"Angular velocity on X, Y, Z axes"),
    ("heart_rate_max30100","Heart Rate Sensor (MAX30100)","sensor","BPM","#fb7185","readonly",30,250,"Optical pulse oximetry and heart rate"),
    ("ir_sensor","IR Sensor","sensor","","#854d0e","readonly",0,1,"Infrared obstacle or object detection"),
    ("joystick","Joystick Module","sensor","X/Y","#c026d3","readonly",0,1023,"Dual-axis analog joystick with button"),
    ("lcd_i2c","LCD Display (I2C)","actuator","","#7c3aed","text",0,0,"16x2 or 20x4 LCD display via I2C"),
    ("led","LED","actuator","","#facc15","toggle",0,1,"Single LED output indicator"),
    ("led_strip_ws2812b","LED Strip (WS2812B)","actuator","","#e879f9","color",0,255,"RGB addressable LED strip (NeoPixel)"),
    ("light_bh1750","Light Sensor (BH1750)","sensor","lux","#fde68a","readonly",0,65535,"Ambient light intensity measurement"),
    ("microphone","Microphone / Sound Sensor","sensor","dB","#fb923c","readonly",0,120,"Analog sound level detection"),
    ("moisture_soil","Soil Moisture Sensor","sensor","%","#65a30d","readonly",0,100,"Capacitive soil moisture measurement"),
    ("motion_pir","Motion Sensor (PIR HC-SR501)","sensor","","#f59e0b","readonly",0,1,"Passive infrared human motion detection"),
    ("ph_sensor","pH Sensor","sensor","pH","#86efac","readonly",0,14,"Liquid pH level measurement"),
    ("rain_sensor","Rain Sensor","sensor","%","#38bdf8","readonly",0,100,"Analog/digital rain drop detection"),
    ("relay_module","Relay Module","actuator","","#f87171","toggle",0,1,"Switches high-voltage loads (AC/DC)"),
    ("rfid_rc522","RFID Reader (RC522)","sensor","UID","#a78bfa","readonly",0,0,"13.56MHz RFID card/tag reading"),
    ("servo_motor","Servo Motor","actuator","deg","#34d399","slider",0,180,"Position-controlled servo (0-180 deg)"),
    ("solenoid_valve","Solenoid Valve","actuator","","#60a5fa","toggle",0,1,"Electrically-controlled fluid valve"),
    ("sound_sensor","Sound Sensor (KY-038)","sensor","","#fb923c","readonly",0,1,"Digital clap / sound trigger"),
    ("stepper_motor","Stepper Motor","actuator","steps","#94a3b8","slider",0,200,"Precise position stepper motor control"),
    ("touch_ttp223","Touch Sensor (TTP223)","sensor","","#f472b6","readonly",0,1,"Capacitive touch detection"),
    ("uv_ml8511","UV Sensor (ML8511)","sensor","mW/cm2","#fcd34d","readonly",0,15,"Ultraviolet light intensity measurement"),
    ("vibration_sw420","Vibration Sensor (SW-420)","sensor","","#fb7185","readonly",0,1,"Vibration and tilt detection switch"),
    ("voltage_sensor","Voltage Sensor","sensor","V","#fbbf24","readonly",0,25,"DC voltage measurement up to 25V"),
    ("weight_hx711","Weight Sensor (HX711)","sensor","g","#a8a29e","readonly",0,10000,"Load cell amplifier for weight/force"),
    ("wind_anemometer","Wind Speed Anemometer","sensor","km/h","#7dd3fc","readonly",0,200,"Measures wind speed and direction"),
]

def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn

def init_db():
    conn = get_conn()
    c = conn.cursor()
    c.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            username      TEXT NOT NULL UNIQUE,
            email         TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            api_key       TEXT NOT NULL DEFAULT '',
            created_at    DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS components (
            id           TEXT PRIMARY KEY,
            name         TEXT NOT NULL,
            category     TEXT NOT NULL,
            unit         TEXT,
            color        TEXT DEFAULT '#6366f1',
            control_type TEXT DEFAULT 'readonly',
            min_val      REAL DEFAULT 0,
            max_val      REAL DEFAULT 100,
            description  TEXT
        );
        CREATE TABLE IF NOT EXISTS projects (
            id         TEXT PRIMARY KEY,
            name       TEXT NOT NULL,
            user_id    INTEGER,
            api_key    TEXT NOT NULL DEFAULT '',
            last_seen  DATETIME,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS project_components (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id   TEXT NOT NULL,
            component_id TEXT NOT NULL,
            custom_name  TEXT,
            position     INTEGER DEFAULT 0,
            alert_min    REAL,
            alert_max    REAL,
            added_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
            FOREIGN KEY (component_id) REFERENCES components(id),
            UNIQUE(project_id, component_id)
        );
        CREATE TABLE IF NOT EXISTS readings (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id   TEXT NOT NULL,
            component_id TEXT NOT NULL,
            value        TEXT NOT NULL,
            recorded_at  DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS commands (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id   TEXT NOT NULL,
            component_id TEXT NOT NULL,
            action       TEXT NOT NULL,
            value        TEXT,
            status       TEXT DEFAULT 'pending',
            created_at   DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS thresholds (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            component_id  TEXT NOT NULL,
            min_value     REAL,
            max_value     REAL,
            alert_enabled INTEGER DEFAULT 1,
            created_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (component_id) REFERENCES components(id)
        );
        CREATE TABLE IF NOT EXISTS alerts (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            component_id    TEXT NOT NULL,
            project_id      TEXT NOT NULL,
            reading_value   REAL NOT NULL,
            threshold_type  TEXT NOT NULL,
            threshold_value REAL,
            created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
            acknowledged    INTEGER DEFAULT 0,
            FOREIGN KEY (component_id) REFERENCES components(id),
            FOREIGN KEY (project_id) REFERENCES projects(id)
        );
        CREATE TABLE IF NOT EXISTS settings (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            key         TEXT NOT NULL UNIQUE,
            value       TEXT NOT NULL,
            updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_readings_proj_comp ON readings(project_id, component_id, recorded_at DESC);
        CREATE INDEX IF NOT EXISTS idx_commands_proj ON commands(project_id, status);
        CREATE INDEX IF NOT EXISTS idx_projects_user ON projects(user_id);
        CREATE INDEX IF NOT EXISTS idx_alerts_component ON alerts(component_id, acknowledged);
        CREATE INDEX IF NOT EXISTS idx_alerts_project ON alerts(project_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_thresholds_component ON thresholds(component_id);
    """)
    # Migrate existing DB
    for col, defval in [("api_key","''"),("last_seen","NULL"),("user_id","NULL")]:
        try: c.execute(f"ALTER TABLE projects ADD COLUMN {col} TEXT DEFAULT {defval}")
        except: pass
    # Add api_key to users if not exists
    try: c.execute("ALTER TABLE users ADD COLUMN api_key TEXT DEFAULT ''")
    except: pass
    for col in ["alert_min","alert_max"]:
        try: c.execute(f"ALTER TABLE project_components ADD COLUMN {col} REAL")
        except: pass
    # Seed library
    for row in COMPONENT_LIBRARY:
        c.execute("INSERT OR IGNORE INTO components (id,name,category,unit,color,control_type,min_val,max_val,description) VALUES (?,?,?,?,?,?,?,?,?)", row)
    # Generate missing api_keys for projects
    for p in c.execute("SELECT id FROM projects WHERE api_key IS NULL OR api_key=''").fetchall():
        c.execute("UPDATE projects SET api_key=? WHERE id=?", (secrets.token_hex(16), p["id"]))
    # Generate missing api_keys for users
    for u in c.execute("SELECT id FROM users WHERE api_key IS NULL OR api_key=''").fetchall():
        c.execute("UPDATE users SET api_key=? WHERE id=?", (secrets.token_hex(16), u["id"]))
    # Initialize settings with default values
    try:
        c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('data_retention_days', '30')")
    except: pass
    conn.commit()
    conn.close()
    print("Database initialised.")

def get_retention_days():
    """Get the current data retention days setting."""
    conn = get_conn()
    setting = conn.execute("SELECT value FROM settings WHERE key='data_retention_days'").fetchone()
    conn.close()
    return int(setting["value"]) if setting else DATA_RETENTION_DAYS

def cleanup_old_readings():
    """Delete readings older than the retention period. Returns count of deleted readings."""
    retention_days = get_retention_days()
    conn = get_conn()
    c = conn.cursor()
    # Get count before deletion for logging
    c.execute("""
        SELECT COUNT(*) FROM readings 
        WHERE recorded_at < datetime('now', '-' || ? || ' days')
    """, (retention_days,))
    count = c.fetchone()[0]
    # Delete old readings
    c.execute("""
        DELETE FROM readings 
        WHERE recorded_at < datetime('now', '-' || ? || ' days')
    """, (retention_days,))
    conn.commit()
    conn.close()
    print(f"Data cleanup: Deleted {count} readings older than {retention_days} days")
    return count

if __name__ == "__main__":
    init_db()
