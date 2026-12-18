import os
import json
import re
import sqlite3
import urllib.request
import urllib.parse
from datetime import datetime
from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from werkzeug.security import generate_password_hash, check_password_hash
from groq import Groq

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "sahayak-dev-secret-change-in-render")

DB_PATH = os.path.join(os.path.dirname(__file__), "sahayak.db")

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS buildings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            type TEXT DEFAULT 'Public Place',
            ramp INTEGER DEFAULT 0,
            lift INTEGER DEFAULT 0,
            washroom INTEGER DEFAULT 0,
            braille INTEGER DEFAULT 0,
            note TEXT DEFAULT '',
            barrier_alert TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    count = c.execute("SELECT COUNT(*) FROM buildings").fetchone()[0]
    if count == 0:
        sample_places = [
            ("MY Hospital (Maharaja Yeshwantrao)", "Hospital", 1, 1, 1, 0, "Main gate has a wide wheelchair ramp; lift is available near the reception.", ""),
            ("State Bank of India — Main Branch", "Bank", 1, 0, 0, 0, "Side entrance has a gentle ramp for wheelchair access.", ""),
            ("District Government Hospital", "Hospital", 1, 1, 1, 1, "Accessible washroom on ground floor near OPD.", ""),
            ("Central Bus Stand", "Public Place", 1, 0, 0, 0, "Slope entry at platform 1; ask staff for assistance.", ""),
        ]
        c.executemany(
            """INSERT INTO buildings (name, type, ramp, lift, washroom, braille, note, barrier_alert)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            sample_places
        )
    conn.commit()
    conn.close()

init_db()

def get_groq_client():
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        raise ValueError("GROQ_API_KEY environment variable is not set.")
    return Groq(api_key=api_key)

def find_active_models(client):
    vision_model = None
    text_model = None
    try:
        models_list = [m.id for m in client.models.list().data]
        vision_priority = [
            "qwen/qwen3.8-27b",
            "meta-models/muse-spark-open",
            "qwen/qwen3.6-27b",
        ]
        for vm in vision_priority:
            if vm in models_list:
                vision_model = vm
                break

        if not vision_model:
            vision_keywords = ("vision", "qwen3.8", "qwen3.6", "muse-spark", "scout", "maverick", "llava")
            for mid in models_list:
                lower = mid.lower()
                if any(k in lower for k in vision_keywords):
                    vision_model = mid
                    break

        text_priority = [
            "llama-3.3-70b-versatile",
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
            "llama-3.1-8b-instant",
        ]
        for tm in text_priority:
            if tm in models_list:
                text_model = tm
                break

        if not text_model and models_list:
            text_model = models_list[0]
    except Exception as e:
        print("MODEL LIST ERROR:", repr(e))
        vision_model = "qwen/qwen3.8-27b"
        text_model = "llama-3.3-70b-versatile"

    return vision_model, text_model

def parse_json_safely(raw_text, fallback_dict):
    if not raw_text:
        return fallback_dict
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except Exception:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except Exception:
                pass
    return fallback_dict

@app.route("/api/signup", methods=["POST"])
def signup():
    data = request.get_json(force=True) or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    if not name or not email or len(password) < 4:
        return jsonify({"error": "Name, valid email, and password (4+ chars) are required."}), 400
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            (name, email, generate_password_hash(password))
        )
        conn.commit()
        user_id = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()[0]
        conn.close()
        session["user_id"] = user_id
        session["user_name"] = name
        session["user_email"] = email
        return jsonify({"ok": True, "name": name})
    except sqlite3.IntegrityError:
        return jsonify({"error": "An account with this email already exists. Please log in."}), 409

@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json(force=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    conn.close()
    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "Invalid email or password."}), 401
    session["user_id"] = user["id"]
    session["user_name"] = user["name"]
    session["user_email"] = user["email"]
    return jsonify({"ok": True, "name": user["name"]})

@app.route("/login")
def login_page():
    if "user_id" in session:
        return redirect(url_for("index"))
    return render_template("auth.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.route("/")
def index():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM buildings ORDER BY id DESC").fetchall()
    conn.close()
    buildings = [dict(r) for r in rows]
    return render_template(
        "index.html",
        buildings=buildings,
        is_logged_in=("user_id" in session),
        user_name=session.get("user_name", "")
    )

@app.route("/api/buildings/add", methods=["POST"])
def add_building():
    data = request.get_json(force=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Place name is required"}), 400
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """INSERT INTO buildings (name, type, ramp, lift, washroom, braille, note, barrier_alert, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            name,
            data.get("type", "Public Place"),
            1 if data.get("ramp") else 0,
            1 if data.get("lift") else 0,
            1 if data.get("washroom") else 0,
            1 if data.get("braille") else 0,
            (data.get("note") or "").strip(),
            "",
            datetime.utcnow().isoformat()
        )
    )
    conn.commit()
    conn.close()
    return jsonify({"ok": True})

@app.route("/api/buildings/flag", methods=["POST"])
def flag_building():
    data = request.get_json(force=True) or {}
    b_id = data.get("id")
    alert_msg = (data.get("alert") or "").strip()
    if not b_id or not alert_msg:
        return jsonify({"error": "Building id and alert message are required"}), 400
    conn = sqlite3.connect(DB_PATH)
    conn.execute("UPDATE buildings SET barrier_alert = ? WHERE id = ?", (alert_msg, b_id))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})

@app.route("/api/nearby", methods=["POST"])
def nearby_landmarks():
    try:
        data = request.get_json(force=True) or {}
        lat = float(data.get("lat"))
        lon = float(data.get("lon"))
        radius = int(data.get("radius", 300))

        query = f"""
        [out:json][timeout:10];
        (
          node["name"](around:{radius},{lat},{lon})["amenity"~"hospital|pharmacy|clinic|bank|atm|bus_station|school|college|police"];
          node["name"](around:{radius},{lat},{lon})["leisure"="park"];
          way["name"](around:{radius},{lat},{lon})["leisure"="park"];
        );
        out center 8;
        """
        url = "https://overpass-api.de/api/interpreter?data=" + urllib.parse.quote(query)
        req = urllib.request.Request(url, headers={"User-Agent": "SahayakApp/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            osm_data = json.loads(resp.read().decode("utf-8"))

        places = []
        seen = set()
        for el in osm_data.get("elements", []):
            tags = el.get("tags", {})
            name = (tags.get("name") or "").strip()
            if not name or name.lower() in seen:
                continue
            seen.add(name.lower())
            kind = tags.get("amenity") or tags.get("leisure") or "landmark"
            places.append({"name": name, "type": kind.replace("_", " ").title()})
            if len(places) >= 5:
                break

        return jsonify({"places": places})
    except Exception as e:
        print("NEARBY ERROR:", repr(e))
        return jsonify({"places": [], "error": str(e)}), 500

@app.route("/api/analyze", methods=["POST"])
def analyze():
    try:
        data = request.get_json(force=True) or {}
        mode = (data.get("mode") or "navigation").strip().lower()
        language = (data.get("language") or "English").strip()
        image_b64 = (data.get("imageBase64") or data.get("image") or "").strip()
        extracted_text = (data.get("extractedText") or "").strip()

        if image_b64 and image_b64.startswith("data:image"):
            image_b64 = image_b64.split(",", 1)[1]

        client = get_groq_client()
        vision_model, text_model = find_active_models(client)
        print(f"MODELS -> vision: {vision_model} | text: {text_model} | mode: {mode} | img_len: {len(image_b64)}")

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
            fallback = {
                "summary": "Could not clearly read the report. Please try again in brighter light or consult your doctor.",
                "readings": [],
                "doctorQuestions": ["What do these readings mean for me?"],
                "spokenScript": "Could not clearly read the report. Please try again in brighter light."
            }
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
            fallback = {
                "summary": "Please confirm this prescription with a doctor or pharmacist.",
                "medicines": [],
                "doctorQuestions": ["When should I take each medicine?"],
                "spokenScript": "Please confirm this prescription with a doctor or pharmacist."
            }
        elif mode == "medicine_lookup":
            prompt = f"""You are a kind pharmacist helper. The user spoke or typed the name of a medicine: "{extracted_text}".
Explain this medicine in very simple, everyday {language} for an elderly patient. Remind them to follow their doctor's prescribed dose.
Return ONLY valid JSON:
{{
  "summary": "1-2 simple sentences on what this medicine is for",
  "medicines": [
    {{
      "name": "{extracted_text}",
      "purpose": "Simple purpose in {language}",
      "timing": "General typical timing in {language} (e.g., as advised by doctor)",
      "warning": "Short safety note in {language}"
    }}
  ],
  "doctorQuestions": ["Simple question to ask a pharmacist in {language}"],
  "spokenScript": "A warm, clear 2-3 sentence spoken explanation in {language}."
}}"""
            fallback = {
                "summary": f"Information for {extracted_text}. Please confirm dosing with your doctor.",
                "medicines": [],
                "doctorQuestions": ["Is this medicine right for me?"],
                "spokenScript": f"Please ask your doctor or pharmacist before taking {extracted_text}."
            }
        else:
            prompt = f"""You are a mobility assistant for a blind person walking outside.
Respond in very simple, short {language}.
Mention: (1) stairs, steps going up or down, curbs, or drop-offs, (2) zebra crossings or traffic lights, (3) vehicles or obstacles in front, and (4) shop signs or landmarks with direction (left, right, straight ahead).
Safety rule: Never say "it is safe to cross" or "no obstacle" if you cannot clearly see the ground ahead. If you see stairs or steps, ALWAYS set "hazardAlert": true.
Return ONLY valid JSON:
{{
  "hazardAlert": true or false,
  "spokenInstruction": "1-2 short, clear sentences in {language} starting with the most important obstacle or direction."
}}"""
            fallback = {
                "hazardAlert": True,
                "spokenInstruction": "Could not clearly see obstacles ahead. Please move carefully."
            }

        if mode in ("guide", "navigation") and (not vision_model or not image_b64):
            return jsonify({
                "hazardAlert": True,
                "spokenInstruction": "Camera vision model is currently unavailable. Please move carefully and do not rely on this screen for obstacles."
            })

        use_vision = bool(image_b64 and vision_model and mode != "medicine_lookup")
        raw_reply = ""

        if use_vision:
            try:
                completion = client.chat.completions.create(
                    model=vision_model,
                    messages=[
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {
                                    "type": "image_url",
                                    "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}
                                }
                            ]
                        }
                    ],
                    temperature=0.2,
                    max_tokens=700,
                )
                raw_reply = completion.choices[0].message.content or ""
            except Exception as ve:
                print("VISION CALL FAILED:", repr(ve))
                if mode in ("guide", "navigation"):
                    return jsonify({
                        "hazardAlert": True,
                        "spokenInstruction": "Vision scan failed for this frame. Please move carefully and try scanning again."
                    })
                use_vision = False

        if not use_vision:
            text_content = extracted_text if extracted_text else "No readable text detected in view."
            completion = client.chat.completions.create(
                model=text_model,
                messages=[
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": f"Input text:\n{text_content}"}
                ],
                temperature=0.2,
                max_tokens=700,
            )
            raw_reply = completion.choices[0].message.content or ""

        parsed = parse_json_safely(raw_reply, fallback)
        return jsonify(parsed)

    except Exception as e:
        print("FULL ERROR:", repr(e))
        return jsonify({"error": str(e)}), 500

@app.route("/api/chat", methods=["POST"])
def chat():
    try:
        data = request.get_json(force=True) or {}
        message = (data.get("message") or "").strip()
        language = (data.get("language") or "English").strip()
        if not message:
            return jsonify({"reply": "Please ask a question."})

        client = get_groq_client()
        _, text_model = find_active_models(client)

        system_prompt = (
            f"You are Sahayak, a warm, empathetic accessibility and health companion in India. "
            f"Reply in very simple, short, clear {language} (2-3 sentences max) so it is easy to listen to aloud. "
            f"Do not diagnose medical conditions; remind users to consult a doctor for serious symptoms."
        )
        completion = client.chat.completions.create(
            model=text_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": message}
            ],
            temperature=0.4,
            max_tokens=300,
        )
        reply = (completion.choices[0].message.content or "").strip()
        return jsonify({"reply": reply})
    except Exception as e:
        print("CHAT ERROR:", repr(e))
        return jsonify({"error": str(e)}), 500

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)
