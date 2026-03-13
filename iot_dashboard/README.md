# IoTHub — Universal IoT Dashboard

A Flask + SQLite web dashboard for any Arduino or ESP32 project.
Pick sensors from a 43-component library, see live readings, and control actuators.

---

## Quick Start

```bash
# 1. Install dependency
pip install flask

# 2. Initialize and run
python app.py
# → http://localhost:5000
```

---

## How It Works

1. **Create a project** on the home page — give it a name and a short ID (e.g. `GREENHOUSE01`)
2. **Add components** from the A–Z library — sensors and actuators
3. **Copy the Arduino code** from the Arduino Code page
4. **Flash your device** — it will POST readings to `/api/data` every 5 seconds
5. **Watch your dashboard** update live via Server-Sent Events

---

## Arduino Integration

The ESP32/Arduino sends a JSON POST to your server:

```json
POST http://YOUR_SERVER:5000/api/data
{
  "project_id": "GREENHOUSE01",
  "readings": [
    { "component_id": "dht22",      "value": "24.5" },
    { "component_id": "motion_pir", "value": "1"    }
  ]
}
```

The response includes any pending actuator commands:

```json
{
  "status": "ok",
  "commands": [
    { "component_id": "relay_module", "action": "set", "value": "1" }
  ]
}
```

---

## File Structure

```
iot_dashboard/
├── app.py          ← Flask routes and SSE broker
├── database.py     ← SQLite schema + 43-component library
├── requirements.txt
├── templates/
│   ├── base.html
│   ├── index.html      ← Project selector
│   ├── dashboard.html  ← Live dashboard
│   ├── library.html    ← Full component library
│   └── arduino.html    ← Code generator
└── static/
    ├── css/style.css   ← Dark theme design system
    └── js/dashboard.js ← SSE, controls, charts, modals
```

---

## Component Library (43 components)

| Category  | Components |
|-----------|-----------|
| Sensors   | Accelerometer, Air Quality, Barometric Pressure, CO2, Color, Current, Distance, Dust, Flame, Flow, Gas, GPS, Gyroscope, Heart Rate, IR, Joystick, Light, Microphone, Motion (PIR), pH, Rain, RFID, Soil Moisture, Sound, Temperature (DS18B20, DHT11, DHT22), Touch, UV, Vibration, Voltage, Weight, Wind Speed |
| Actuators | Buzzer, DC Motor, Fan, LCD Display, LED, LED Strip (RGB), Relay, Servo, Solenoid Valve, Stepper Motor |

---

## API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/data` | Arduino sends readings, receives commands |
| GET | `/api/commands/{project_id}` | Poll pending commands (alternative) |
| GET | `/api/history/{project_id}/{component_id}` | Chart history data |
| POST | `/api/control` | Dashboard sends command to actuator |
| GET | `/api/library` | Full component library (JSON) |
| POST | `/api/project/{id}/components` | Add component to project |
| DELETE | `/api/project/{id}/components/{cid}` | Remove component |
| PUT | `/api/project/{id}/components/{cid}/rename` | Rename component |

---

## Production Deployment

```bash
pip install gunicorn
gunicorn -w 1 -b 0.0.0.0:5000 app:app
# Note: use 1 worker for SSE to work correctly
```
