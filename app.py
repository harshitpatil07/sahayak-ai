import os
import json
import sqlite3
from pathlib import Path
from flask import Flask, render_template, request, jsonify, send_from_directory
from groq import Groq

app = Flask(__name__)
DB_PATH = Path(__file__).resolve().parent / "sahayak.db"

DEFAULT_BUILDINGS = [
    ("District Civil Hospital", "Hospital", 1, 1, 1, 1, "Wide wheelchair ramp at Gate 2; talking elevator inside Block A."),
    ("State Bank Main Branch", "Bank", 1, 0, 0, 0, "Ramp at main entrance; ground floor help desk available."),
    ("City Care Polyclinic", "Hospital", 0, 0, 0, 0, "4 steep stairs at entrance. No wheelchair ramp or lift."),
    ("Central Bus Terminus", "Public Place", 1, 0, 1, 1, "Tactile path from ticket counter to Platform 1; accessible toilet near Gate 1.")
]

def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS buildings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                type TEXT NOT NULL,
                ramp INTEGER DEFAULT 0,
                lift INTEGER DEFAULT 0,
                washroom INTEGER DEFAULT 0,
                braille INTEGER DEFAULT 0,
                note TEXT DEFAULT '',
                barrier_alert TEXT DEFAULT ''
            )
        """)
        count = conn.execute("SELECT COUNT(*) FROM buildings").fetchone()[0]
        if count == 0:
            conn.executemany(
                "INSERT INTO buildings (name, type, ramp, lift, washroom, braille, note) VALUES (?, ?, ?, ?, ?, ?, ?)",
                DEFAULT_BUILDINGS
            )
        conn.commit()

def get_buildings():
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM buildings ORDER BY id DESC").fetchall()
        return [
            {
                "id": str(r["id"]),
                "name": r["name"],
                "type": r["type"],
                "ramp": bool(r["ramp"]),
                "lift": bool(r["lift"]),
                "washroom": bool(r["washroom"]),
                "braille": bool(r["braille"]),
                "note": r["note"],
                "barrier_alert": r["barrier_alert"]
            }
            for r in rows
        ]

def get_groq_key():
    env_file = Path(__file__).resolve().parent / ".env"
    if env_file.exists():
        raw = env_file.read_text(encoding="utf-8", errors="ignore").strip()
        for line in raw.splitlines():
            line = line.strip()
            if line.startswith("GROQ_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
            if line.startswith("gsk_"):
                return line.strip('"').strip("'")
    return os.getenv("GROQ_API_KEY", "").strip()

def find_active_models(client):
    available = [m.id for m in client.models.list().data]
    vision_keywords = ["scout", "maverick", "vision", "pixtral", "qwen2.5-vl", "qwen-vl", "gemma-3"]
    vision_model = next((m for m in available if any(k in m.lower() for k in vision_keywords)), None)

    preferred_text = ["llama-3.3-70b-versatile", "openai/gpt-oss-120b", "llama-3.1-8b-instant"]
    text_model = next((m for m in preferred_text if m in available), available[0] if available else "llama-3.3-70b-versatile")
    return vision_model, text_model

@app.route("/")
def home():
    return render_template("index.html", buildings=get_buildings())

@app.route("/manifest.json")
def manifest():
    return send_from_directory("static", "manifest.json")

@app.route("/sw.js")
def service_worker():
    return send_from_directory("static", "sw.js", mimetype="application/javascript")

@app.route("/api/buildings/flag", methods=["POST"])
def flag_barrier():
    data = request.get_json() or {}
    building_id = data.get("id")
    alert_text = data.get("alert", "").strip()
    if not building_id:
        return jsonify({"error": "Missing building ID"}), 400
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("UPDATE buildings SET barrier_alert = ? WHERE id = ?", (alert_text, building_id))
        conn.commit()
    return jsonify({"ok": True, "alert": alert_text})

@app.route("/api/buildings/add", methods=["POST"])
def add_building():
    data = request.get_json() or {}
    name = data.get("name", "").strip()
    btype = data.get("type", "Public Place").strip()
    if not name:
        return jsonify({"error": "Place name is required"}), 400
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO buildings (name, type, ramp, lift, washroom, braille, note) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                name,
                btype,
                1 if data.get("ramp") else 0,
                1 if data.get("lift") else 0,
                1 if data.get("washroom") else 0,
                1 if data.get("braille") else 0,
                data.get("note", "").strip() or "Added by community member."
            )
        )
        conn.commit()
    return jsonify({"ok": True})

@app.route("/api/analyze", methods=["POST"])
def analyze():
    api_key = get_groq_key()
    if not api_key:
        return jsonify({"error": "GROQ_API_KEY is missing in .env! Paste your gsk_... key and press Ctrl+S."}), 400

    try:
        client = Groq(api_key=api_key)
        vision_model, text_model = find_active_models(client)

        data = request.get_json()
        image_b64 = data.get("imageBase64", "")
        mime_type = data.get("mimeType", "image/jpeg")
        extracted_text = data.get("extractedText", "").strip()
        mode = data.get("mode")
        language = data.get("language", "Hindi")

        if mode == "medical":
            prompt = f"""You are a kind rural healthcare helper. Read this medical report.
Explain it in very simple, everyday {language} that an elderly person from a village can easily understand. Avoid medical jargon. Keep responses concise.
Return ONLY valid JSON with this exact format:
{{
  "summary": "2-3 simple sentences explaining what this report says",
  "readings": [
    {{ "test": "Test name", "value": "Patient value", "normalRange": "Normal range", "status": "Normal / Slightly High / High / Low" }}
  ],
  "doctorQuestions": ["Simple question 1 in {language}", "Simple question 2 in {language}", "Simple question 3 in {language}"],
  "spokenScript": "A warm, clear 3-4 sentence paragraph in {language} explaining the result, normal range, and questions to ask the doctor."
}}"""
        elif mode == "prescription":
            prompt = f"""You are a kind pharmacist helper. Read this prescription or medicine strip text.
Explain it in very simple, everyday {language} for an elderly patient or family member.
Do not guess missing dosages; if something is unclear or looks handwritten, tell them to confirm with their doctor or pharmacist.
Return ONLY valid JSON with this exact format:
{{
  "summary": "2 simple sentences explaining what this prescription is for and a reminder to verify with a doctor/pharmacist",
  "medicines": [
    {{
      "name": "Medicine name",
      "purpose": "Simple purpose in {language}",
      "timing": "e.g., Morning & Night / After food in {language}",
      "warning": "Short safety note in {language}"
    }}
  ],
  "doctorQuestions": ["Simple question 1 in {language}", "Simple question 2 in {language}"],
  "spokenScript": "A warm, clear paragraph in {language} reading each medicine, when to take it, and reminding to confirm with the pharmacist."
}}"""
        else:
            prompt = f"""You are a mobility assistant for a blind person walking outside.
Respond in very simple, short {language}.
Mention: (1) zebra crossings or traffic lights, (2) vehicles, stairs, or obstacles in front, and (3) shop signs, landmarks, or hospital doors with direction (left, right, straight ahead).
Safety rule: Never say "it is safe to cross"; only describe what is visible.
Return ONLY valid JSON:
{{
  "hazardAlert": true or false,
  "spokenInstruction": "1-2 short, clear sentences in {language} starting with the most important obstacle or direction."
}}"""

        if vision_model and image_b64:
            try:
                completion = client.chat.completions.create(
                    model=vision_model,
                    messages=[
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{image_b64}"}},
                            ],
                        }
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.3,
                    max_tokens=4096,
                )
                return jsonify(json.loads(completion.choices[0].message.content))
            except Exception as vision_err:
                print("Vision model unavailable, using browser OCR + text LLM:", vision_err)

        if not extracted_text:
            extracted_text = "No readable text detected in view."

        completion = client.chat.completions.create(
            model=text_model,
            messages=[
                {
                    "role": "user",
                    "content": f"{prompt}\n\nText read from image:\n{extracted_text}",
                }
            ],
            response_format={"type": "json_object"},
            temperature=0.3,
            max_tokens=4096,
        )
        return jsonify(json.loads(completion.choices[0].message.content))

    except Exception as e:
        print("FULL ERROR:", e)
        return jsonify({"error": str(e)}), 500

init_db()

if __name__ == "__main__":
    app.run(debug=True, port=5000)