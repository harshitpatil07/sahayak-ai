import json
import os
import re
from datetime import datetime, timezone

import requests
from flask import (
    Flask,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "sahayak-dev-secret-change-in-prod")

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_VISION_MODEL = os.environ.get("GROQ_VISION_MODEL", "meta-llama/llama-4-maverick-17b-128e-instruct")
GROQ_TEXT_MODEL = os.environ.get("GROQ_TEXT_MODEL", "llama-3.3-70b-versatile")
GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()

# In-memory store for demo/Render (replace with SQLite for persistent storage across restarts)
BUILDINGS = [
    {
        "id": "1",
        "name": "AIIMS Hospital",
        "type": "Hospital",
        "ramp": True,
        "lift": True,
        "washroom": True,
        "braille": False,
        "note": "Wheelchair ramp at main entrance and emergency gate. Assistance desk inside lobby.",
        "barrier_alert": "",
        "barrier": None,
    },
    {
        "id": "2",
        "name": "City Care Hospital",
        "type": "Hospital",
        "ramp": True,
        "lift": True,
        "washroom": False,
        "braille": False,
        "note": "Ramp available at the side gate near parking.",
        "barrier_alert": "",
        "barrier": None,
    },
    {
        "id": "3",
        "name": "State Bank of India - Main Branch",
        "type": "Bank",
        "ramp": True,
        "lift": False,
        "washroom": False,
        "braille": True,
        "note": "Ground floor counter with ramp access and Braille keypad on ATM.",
        "barrier_alert": "",
        "barrier": None,
    },
]

VERIFIED_SURVEYS = [
    {
        "name": "AIIMS Hospital",
        "match_keywords": ["aiims", "all india institute of medical sciences"],
        "status": "Recently verified",
        "wheelchair": "Available",
        "ramp": "Available",
        "washroom": "Needs verification",
        "last_verified": "10 December 2026",
        "verified_by": "Hospital administrator",
    },
    {
        "name": "City Care Hospital",
        "match_keywords": ["city care"],
        "status": "Recently verified",
        "wheelchair": "Available",
        "ramp": "Available",
        "washroom": "Needs verification",
        "last_verified": "10 December 2026",
        "verified_by": "Hospital administrator",
    },
]

USERS = {
    "demo@sahayak.in": {"name": "Sahayak Demo", "password": "demo"},
}


def extract_json(text: str):
    """Safely extract a JSON object from an LLM response."""
    if not text:
        return None
    text = text.strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except Exception:
            return None
    return None


def call_groq(messages, model=GROQ_TEXT_MODEL, temperature=0.2, max_tokens=500):
    if not GROQ_API_KEY:
        return None, "GROQ_API_KEY is not configured in the server environment."
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    try:
        res = requests.post(GROQ_API_URL, headers=headers, json=payload, timeout=25)
        data = res.json()
        if res.status_code != 200:
            err = (data.get("error") or {}).get("message") or f"Groq API error ({res.status_code})"
            return None, err
        content = data["choices"][0]["message"]["content"]
        return content, None
    except Exception as e:
        return None, str(e)


@app.route("/")
def index():
    return render_template(
        "index.html",
        buildings=BUILDINGS,
        is_logged_in=bool(session.get("user_email")),
        user_name=session.get("user_name", ""),
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        name = (request.form.get("name") or "").strip()
        if email:
            session["user_email"] = email
            session["user_name"] = name or USERS.get(email, {}).get("name") or email.split("@")[0].title()
            return redirect(url_for("index"))
    return (
        """
        <!DOCTYPE html>
        <html lang="en">
        <head>
          <meta charset="UTF-8" />
          <meta name="viewport" content="width=device-width, initial-scale=1.0" />
          <title>Login — Sahayak</title>
          <script src="https://cdn.tailwindcss.com"></script>
        </head>
        <body class="min-h-screen bg-[#FAF8F5] flex items-center justify-center p-4">
          <form method="POST" class="w-full max-w-sm bg-white border border-stone-200 rounded-3xl p-6 shadow-sm space-y-4">
            <h1 class="text-2xl font-extrabold text-teal-900">Sign in to Sahayak</h1>
            <p class="text-xs text-stone-500">Sign in to add places or report accessibility barriers.</p>
            <input name="name" type="text" placeholder="Your name (optional)" class="w-full border border-stone-300 rounded-xl px-3 py-2.5 text-sm" />
            <input name="email" type="email" required placeholder="Email address" class="w-full border border-stone-300 rounded-xl px-3 py-2.5 text-sm" />
            <button type="submit" class="w-full py-3 bg-teal-700 hover:bg-teal-800 text-white font-bold rounded-xl text-sm">Continue</button>
            <a href="/" class="block text-center text-xs font-semibold text-teal-800 hover:underline">Back to Sahayak</a>
          </form>
        </body>
        </html>
        """,
        200,
    )


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/manifest.json")
def manifest():
    if os.path.exists(os.path.join(app.root_path, "static", "manifest.json")):
        return send_from_directory("static", "manifest.json")
    return jsonify(
        {
            "name": "Sahayak",
            "short_name": "Sahayak",
            "start_url": "/",
            "display": "standalone",
            "theme_color": "#0F766E",
            "background_color": "#FAF8F5",
        }
    )


@app.route("/sw.js")
def service_worker():
    if os.path.exists(os.path.join(app.root_path, "static", "sw.js")):
        return send_from_directory("static", "sw.js", mimetype="application/javascript")
    return ("self.addEventListener('fetch', () => {});", 200, {"Content-Type": "application/javascript"})


@app.route("/api/buildings/add", methods=["POST"])
def add_building():
    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Place name is required"}), 400

    new_id = str(len(BUILDINGS) + 1)
    BUILDINGS.insert(
        0,
        {
            "id": new_id,
            "name": name,
            "type": (data.get("type") or "Public Place").strip(),
            "ramp": bool(data.get("ramp")),
            "lift": bool(data.get("lift")),
            "washroom": bool(data.get("washroom")),
            "braille": bool(data.get("braille")),
            "note": (data.get("note") or "Added by community.").strip(),
            "barrier_alert": "",
            "barrier": None,
        },
    )
    return jsonify({"ok": True, "id": new_id})


@app.route("/api/buildings/flag", methods=["POST"])
def flag_barrier():
    data = request.get_json() or {}
    bid = str(data.get("id") or "")
    alert_text = (data.get("alert") or "").strip()
    if not bid or not alert_text:
        return jsonify({"error": "Building ID and alert text are required"}), 400

    for b in BUILDINGS:
        if str(b.get("id")) == bid:
            b["barrier_alert"] = alert_text
            b["barrier"] = {
                "text": alert_text,
                "status": "pending",
                "reported_by": session.get("user_name", "Community member"),
                "reported_at": datetime.now(timezone.utc).isoformat(),
                "confirms": 1,
                "resolves": 0,
            }
            return jsonify({"ok": True})
    return jsonify({"error": "Building not found"}), 404


@app.route("/api/buildings/verify_flag", methods=["POST"])
def verify_flag():
    data = request.get_json() or {}
    bid = str(data.get("id") or "")
    action = (data.get("action") or "").strip()

    for b in BUILDINGS:
        if str(b.get("id")) == bid and b.get("barrier"):
            if action == "confirm":
                b["barrier"]["confirms"] += 1
                if b["barrier"]["confirms"] >= 2:
                    b["barrier"]["status"] = "verified"
            elif action == "resolve":
                b["barrier"]["resolves"] += 1
                if b["barrier"]["resolves"] >= b["barrier"]["confirms"]:
                    b["barrier"] = None
                    b["barrier_alert"] = ""
            return jsonify({"ok": True})

    return jsonify({"error": "Alert not found"}), 404


@app.route("/api/places/search", methods=["POST"])
def search_places_with_accessibility():
    body = request.get_json() or {}
    query = (body.get("query") or "").strip()
    if not query:
        return jsonify({"results": []})

    q_lower = query.lower()
    results = []

    if GOOGLE_MAPS_API_KEY:
        try:
            url = "https://places.googleapis.com/v1/places:searchText"
            headers = {
                "Content-Type": "application/json",
                "X-Goog-Api-Key": GOOGLE_MAPS_API_KEY,
                "X-Goog-FieldMask": "places.displayName,places.formattedAddress,places.accessibilityOptions",
            }
            payload = {"textQuery": query, "maxResultCount": 5}
            res = requests.post(url, headers=headers, json=payload, timeout=8)
            data = res.json()

            for p in data.get("places", []):
                name = (p.get("displayName") or {}).get("text", query)
                acc = p.get("accessibilityOptions") or {}
                has_entrance = acc.get("wheelchairAccessibleEntrance")
                has_restroom = acc.get("wheelchairAccessibleRestroom")

                results.append(
                    {
                        "name": name,
                        "subtitle": p.get("formattedAddress", "Google Maps result"),
                        "status": "Google Maps data",
                        "wheelchair": "Available" if has_entrance else "Needs verification",
                        "ramp": "Available" if has_entrance else "Needs verification",
                        "washroom": "Available" if has_restroom else "Needs verification",
                        "last_verified": "Live from Google Maps",
                        "verified_by": "Google Maps",
                    }
                )
        except Exception:
            pass

    for rec in VERIFIED_SURVEYS:
        if any(k in q_lower for k in rec["match_keywords"]) or q_lower in rec["name"].lower():
            matched = next((r for r in results if rec["name"].lower() in r["name"].lower()), None)
            if matched:
                matched.update(
                    {
                        "status": rec["status"],
                        "wheelchair": rec["wheelchair"],
                        "ramp": rec["ramp"],
                        "washroom": rec["washroom"],
                        "last_verified": rec["last_verified"],
                        "verified_by": rec["verified_by"],
                    }
                )
            else:
                results.insert(
                    0,
                    {
                        "name": rec["name"],
                        "subtitle": "Government / Public Accessibility Survey",
                        "status": rec["status"],
                        "wheelchair": rec["wheelchair"],
                        "ramp": rec["ramp"],
                        "washroom": rec["washroom"],
                        "last_verified": rec["last_verified"],
                        "verified_by": rec["verified_by"],
                    },
                )

    return jsonify({"results": results})


@app.route("/api/analyze", methods=["POST"])
def analyze():
    body = request.get_json() or {}
    mode = body.get("mode", "navigation")
    language = body.get("language", "English")
    image_b64 = body.get("imageBase64", "")
    mime_type = body.get("mimeType", "image/jpeg")
    extracted_text = (body.get("extractedText") or "").strip()

    if mode == "navigation":
        prompt = (
            f"You are a concise mobility assistant for a visually impaired user. "
            f"Describe the main obstacles or path directly ahead in {language}. "
            f"Include an approximate visual distance estimate for each obstacle "
            f"(for example: very close, about 1 to 2 steps ahead, or far). "
            f"Mention direction (left, right, center). "
            f"Return ONLY valid JSON with keys: spokenInstruction (string), hazardAlert (boolean)."
        )
        if image_b64:
            messages = [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime_type};base64,{image_b64}"},
                        },
                    ],
                }
            ]
            raw, err = call_groq(messages, model=GROQ_VISION_MODEL, max_tokens=220)
        else:
            raw, err = call_groq([{"role": "user", "content": prompt}], model=GROQ_TEXT_MODEL, max_tokens=220)

        if err:
            return jsonify({"error": err}), 500
        parsed = extract_json(raw) or {"spokenInstruction": raw, "hazardAlert": False}
        return jsonify(parsed)

    if mode == "medicine_lookup":
        prompt = (
            f"Explain the medicine '{extracted_text}' in plain, reassuring {language} for a patient/family. "
            f"Return ONLY valid JSON with keys: "
            f"summary (string), spokenScript (string), "
            f"medicines (array of objects with name, timing, purpose, warning), "
            f"doctorQuestions (array of strings)."
        )
        raw, err = call_groq([{"role": "user", "content": prompt}], model=GROQ_TEXT_MODEL, max_tokens=600)
        if err:
            return jsonify({"error": err}), 500
        parsed = extract_json(raw) or {"summary": raw, "spokenScript": raw, "medicines": [], "doctorQuestions": []}
        return jsonify(parsed)

    if mode == "prescription":
        prompt = (
            f"Read this prescription/medicine text or image and explain it simply in {language}. "
            f"Do NOT give medical diagnosis. OCR text: {extracted_text}. "
            f"Return ONLY valid JSON with keys: "
            f"summary (string), spokenScript (string), "
            f"medicines (array of objects with name, timing, purpose, warning), "
            f"doctorQuestions (array of strings)."
        )
    else:
        prompt = (
            f"Read this medical lab report text or image and explain it gently in plain {language}. "
            f"Do NOT diagnose; remind user to consult their doctor. OCR text: {extracted_text}. "
            f"Return ONLY valid JSON with keys: "
            f"summary (string), spokenScript (string), "
            f"readings (array of objects with test, value, normalRange, status), "
            f"doctorQuestions (array of strings)."
        )

    if image_b64:
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{image_b64}"},
                    },
                ],
            }
        ]
        raw, err = call_groq(messages, model=GROQ_VISION_MODEL, max_tokens=700)
    else:
        raw, err = call_groq([{"role": "user", "content": prompt}], model=GROQ_TEXT_MODEL, max_tokens=700)

    if err:
        return jsonify({"error": err}), 500

    parsed = extract_json(raw) or {
        "summary": raw,
        "spokenScript": raw,
        "readings": [],
        "medicines": [],
        "doctorQuestions": [],
    }
    return jsonify(parsed)


@app.route("/api/chat", methods=["POST"])
def chat():
    body = request.get_json() or {}
    message = (body.get("message") or "").strip()
    language = body.get("language", "English")
    if not message:
        return jsonify({"error": "Message is empty"}), 400

    messages = [
        {
            "role": "system",
            "content": f"You are Sahayak, a warm, concise accessibility and general health assistant. Reply in {language}.",
        },
        {"role": "user", "content": message},
    ]
    reply, err = call_groq(messages, model=GROQ_TEXT_MODEL, max_tokens=300)
    if err:
        return jsonify({"error": err}), 500
    return jsonify({"reply": reply})


@app.route("/api/nearby", methods=["POST"])
def nearby():
    body = request.get_json() or {}
    lat = body.get("lat")
    lon = body.get("lon")
    radius = int(body.get("radius", 300))
    if lat is None or lon is None:
        return jsonify({"places": []})

    query = f"""
    [out:json][timeout:10];
    (
      node["amenity"~"hospital|clinic|pharmacy|bank"](around:{radius},{lat},{lon});
      node["leisure"="park"](around:{radius},{lat},{lon});
    );
    out 8;
    """
    try:
        res = requests.post("https://overpass-api.de/api/interpreter", data={"data": query}, timeout=10)
        data = res.json()
        places = []
        for el in data.get("elements", []):
            tags = el.get("tags") or {}
            name = tags.get("name")
            if name:
                ptype = tags.get("amenity") or tags.get("leisure") or "landmark"
                places.append({"name": name, "type": ptype})
        return jsonify({"places": places[:6]})
    except Exception:
        return jsonify({"places": []})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
