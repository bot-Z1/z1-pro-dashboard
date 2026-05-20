import sys
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

from flask import Flask, render_template, jsonify, request, session, redirect, url_for
import json
import os
from datetime import datetime

try:
    from pyngrok import ngrok
    ngrok_installed = True
except:
    ngrok_installed = False

app = Flask(__name__)
app.secret_key = 'z1pro_secret_key_2024'

DATA_FILE = "bot_data.json"
OWNER_ID = "1379265753877975182"

def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user_id = request.form.get("user_id", "").strip()
        if user_id == OWNER_ID:
            session["owner"] = True
            session["user_id"] = user_id
            return redirect(url_for("settings"))
        else:
            return render_template("login.html", error="رقم التعريف غير صحيح")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.route("/settings")
def settings():
    if not session.get("owner"):
        return redirect(url_for("login"))
    return render_template("settings.html")

@app.route("/api/stats")
def stats():
    data = load_data()
    return jsonify({
        "guilds": len(data.get("economy", {})),
        "total_users": sum(len(v.get("users", {})) for v in data.get("economy", {}).values()),
        "commands_used": data.get("stats", {}).get("commands", 0)
    })

@app.route("/api/economy")
def economy():
    data = load_data()
    economy_data = data.get("economy", {})
    top_users = []
    for guild, guild_data in economy_data.items():
        for user_id, user_data in guild_data.get("users", {}).items():
            top_users.append({
                "name": user_data.get("name", "Unknown"),
                "cash": user_data.get("cash", 0),
                "bank": user_data.get("bank", 0)
            })
    top_users.sort(key=lambda x: x["cash"] + x["bank"], reverse=True)
    return jsonify(top_users[:10])

@app.route("/api/protections")
def protections():
    data = load_data()
    return jsonify(data.get("protections", {}))

@app.route("/api/logs")
def logs():
    data = load_data()
    return jsonify(data.get("log_channels", {}))

@app.route("/api/owner/settings")
def owner_settings():
    if not session.get("owner"):
        return jsonify({"error": "غير مصرح"}), 403
    data = load_data()
    return jsonify({
        "prefix": data.get("prefix", "!"),
        "owner_id": data.get("owner_id", OWNER_ID),
        "bot_name": data.get("bot_name", "Z1 Pro"),
        "language": data.get("language", "ar"),
        "welcome_enabled": data.get("welcome_enabled", True),
        "economy_enabled": data.get("economy_enabled", True),
        "music_enabled": data.get("music_enabled", True),
        "protection_enabled": data.get("protection_enabled", True)
    })

@app.route("/api/owner/update_settings", methods=["POST"])
def update_settings():
    if not session.get("owner"):
        return jsonify({"error": "غير مصرح"}), 403
    data = load_data()
    settings = request.json
    data["prefix"] = settings.get("prefix", "!")
    data["bot_name"] = settings.get("bot_name", "Z1 Pro")
    data["language"] = settings.get("language", "ar")
    data["welcome_enabled"] = settings.get("welcome_enabled", True)
    data["economy_enabled"] = settings.get("economy_enabled", True)
    data["music_enabled"] = settings.get("music_enabled", True)
    data["protection_enabled"] = settings.get("protection_enabled", True)
    save_data(data)
    return jsonify({"status": "ok", "message": "تم الحفظ بنجاح"})

@app.route("/api/owner/reset_data", methods=["POST"])
def reset_data():
    if not session.get("owner"):
        return jsonify({"error": "غير مصرح"}), 403
    data = load_data()
    data["economy"] = {}
    data["protections"] = {}
    data["log_channels"] = {}
    save_data(data)
    return jsonify({"status": "ok", "message": "تم مسح البيانات"})

@app.route("/api/commands")
def commands_log():
    data = load_data()
    commands = data.get("command_log", [])
    return jsonify(commands[:20])

@app.route("/api/activity")
def activity_log():
    data = load_data()
    activities = data.get("activity_log", [])
    return jsonify(activities[:20])

@app.route("/api/servers")
def servers():
    data = load_data()
    servers = data.get("servers", {})
    return jsonify(servers)

@app.route("/api/invite")
def invite_link():
    bot_id = "1379265753877975182"
    invite_url = f"https://discord.com/oauth2/authorize?client_id={bot_id}&permissions=8&scope=bot%20applications.commands"
    return jsonify({
        "invite_url": invite_url,
        "bot_id": bot_id
    })

if __name__ == "__main__":
    port = 5000
    
    if ngrok_installed:
        try:
            public_url = ngrok.connect(port, bind_tls=True)
            print(f"\n{'='*50}")
            print(f"🌐 رابط لوحة التحكم: {public_url}")
            print(f"📋 رابط الدعوة: {public_url}/login")
            print(f"{'='*50}\n")
        except Exception as e:
            print(f"\n⚠️ ملاحظة: تشغيل ngrok يتطلب توكن مجاني")
            print(f"   سجل من https://dashboard.ngrok.com")
            print(f"   ثم اكتب: ngrok authtoken YOUR_TOKEN\n")
            print(f"🌐 لوحة التحكم تعمل على: http://127.0.0.1:{port}")
    else:
        print(f"🌐 لوحة التحكم تعمل على: http://127.0.0.1:{port}")
        print("📦 للتعطيل على الإنترنت ثبت: pip install pyngrok")
    
    app.run(debug=True, port=port, host='0.0.0.0')