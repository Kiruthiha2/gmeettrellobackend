from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
from datetime import datetime, timedelta
from fpdf import FPDF
import requests
import re
import os
import bcrypt

from dotenv import load_dotenv
import os

from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors


from db import users_col, tasks_col, meetings_col, events_col, captions_col

load_dotenv()
app = Flask(__name__)
CORS(app)





TRELLO_KEY = os.getenv("TRELLO_KEY")
TRELLO_TOKEN = os.getenv("TRELLO_TOKEN")
LIST_ID = os.getenv("LIST_ID")

HIGH_LABEL = "6973769a1559c1bace1132c9"
MEDIUM_LABEL = "69737681a3893b42a1f5720e"
LOW_LABEL = "68fa359ed13643e720baf526"


captions_log = []
created_tasks = set()
meeting_active = True
mom_generated = False

@app.route("/signup", methods=["POST"])
def signup():

    data = request.json
    name = data.get("name")
    email = data.get("email")
    password = data.get("password")

    if not name or not email or not password:
        return jsonify({"error": "All fields required"}), 400

    existing = users_col.find_one({"email": email})

    if existing:
        return jsonify({"error": "User already exists"}), 400

    hashed_password = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())

    users_col.insert_one({
        "name": name,
        "email": email,
        "password": hashed_password
    })

    return jsonify({"message": "Signup successful"})
@app.route("/login", methods=["POST"])
def login():

    data = request.json
    email = data.get("email")
    password = data.get("password")

    user = users_col.find_one({"email": email})

    if not user:
        return jsonify({"error": "User not found"}), 404

    if bcrypt.checkpw(password.encode("utf-8"), user["password"]):

        return jsonify({
            "message": "Login successful",
            "name": user["name"]
        })

    else:
        return jsonify({"error": "Invalid password"}), 401



@app.route("/add-user", methods=["POST"])
def add_user():

    data = request.get_json()
    name = data.get("name", "").strip()

    if not name:
        return jsonify({"error": "Name required"}), 400

    if users_col.find_one({"name": name}):
        return jsonify({"error": "User already exists"}), 400

    users_col.insert_one({
        "name": name,
        "created_at": datetime.now()
    })

    return jsonify({"message": "User added successfully"})


@app.route("/users", methods=["GET"])
def get_users():

    users = []

    for user in users_col.find():
        users.append({
            "id": str(user["_id"]),
            "name": user["name"]
        })

    return jsonify(users)


@app.route("/delete-user/<user_id>", methods=["DELETE"])
def delete_user(user_id):

    from bson import ObjectId
    from bson.errors import InvalidId

    try:
        users_col.delete_one({"_id": ObjectId(user_id)})
    except InvalidId:
        users_col.delete_one({
            "name": {"$regex": f"^{user_id}$", "$options": "i"}
        })

    return jsonify({"message": "User deleted successfully"})


def clean_task_text(task):
    task = task.lower()
    remove_words = ["completely", "please"]
    for word in remove_words:
        task = task.replace(word, "")
    return " ".join(task.split())


def detect_tasks(text):
    users = [u["name"].lower() for u in users_col.find()]
    detected = []

    sentences = re.split(r'[.?!]', text)

    for sentence in sentences:
        sentence = sentence.strip().lower()
        if not sentence:
            continue

        for name in users:
            pattern = fr"\b{name}\b\s+(will|can|shall)\s+([^.?!]+)"
            match = re.search(pattern, sentence)

            if match:
                task = clean_task_text(match.group(2).strip())

                if len(task.split()) < 2:
                    continue

                priority = "medium"
                if "urgent" in sentence:
                    priority = "high"
                elif "later" in sentence:
                    priority = "low"

                detected.append({
                    "user": name.capitalize(),
                    "task": task,
                    "priority": priority
                })

    return detected


def normalize_task(task):
    task = task.lower().replace("the", "")
    return " ".join(task.split())


def deduplicate_tasks(tasks):
    unique = {}
    for t in tasks:
        key = (t["user"].lower(), normalize_task(t["task"]))
        if key not in unique:
            unique[key] = t
    return list(unique.values())


def create_trello_task(user, task, priority="medium"):

    title = f"{user}: {task}".strip().lower()

    if title in created_tasks:
        print("⚠️ Duplicate task ignored:", title)
        return

    created_tasks.add(title)

    label = MEDIUM_LABEL

    if priority == "high":
        label = HIGH_LABEL

    if priority == "low":
        label = LOW_LABEL

    due_date = (datetime.now() + timedelta(days=2)).isoformat()

    payload = {
        "idList": LIST_ID,
        "key": TRELLO_KEY,
        "token": TRELLO_TOKEN,
        "name": f"{user}: {task}",
        "desc": f"Assigned to {user}",
        "idLabels": label,
        "due": due_date
    }

    response = requests.post(
        "https://api.trello.com/1/cards",
        params=payload
    )

    if response.status_code == 200:
        print("✅ Trello card created:", user, task)
    else:
        print("❌ Trello error:", response.text)
        

        
@app.route("/trello-cards", methods=["GET"])
def trello_cards():
    try:
        url = f"https://api.trello.com/1/lists/{LIST_ID}/cards"

        query = {
            "key": TRELLO_KEY,
            "token": TRELLO_TOKEN,
            "cards": "open",
            "card_fields": "name,desc,labels,url"
        }

        response = requests.get(url, params=query)

        if response.status_code != 200:
            return jsonify({"error": "Failed to fetch Trello cards"}), 500

        cards = response.json()
        card_list = []

        for card in cards:

            priority = "None"

            for label in card.get("labels", []):
                if label["id"] == HIGH_LABEL:
                    priority = "High"
                elif label["id"] == MEDIUM_LABEL:
                    priority = "Medium"
                elif label["id"] == LOW_LABEL:
                    priority = "Low"

            card_list.append({
                "id": card["id"],
                "name": card["name"],
                "description": card["desc"],
                "priority": priority,
                "url": card["url"]
            })

        return jsonify(card_list)

    except Exception as e:
        return jsonify({"error": str(e)}), 500
#delete-trello-cards
@app.route("/delete_card", methods=["POST"])
def delete_card():
    data = request.json
    person_name = data.get("name")

    url = f"https://api.trello.com/1/lists/{LIST_ID}/cards"

    params = {
        "key": TRELLO_KEY,
        "token": TRELLO_TOKEN
    }

    response = requests.get(url, params=params)

    if response.status_code != 200:
        return jsonify({"error": "Failed to fetch cards"}), 500

    cards = response.json()

    for card in cards:
        if person_name.lower() in card["name"].lower():

            delete_url = f"https://api.trello.com/1/cards/{card['id']}"

            delete_params = {
                "key": TRELLO_KEY,
                "token": TRELLO_TOKEN
            }

            requests.delete(delete_url, params=delete_params)

            return jsonify({"message": f"Card for {person_name} deleted"})

    return jsonify({"message": "No matching card found"})


# =====================================================
# RECEIVE CAPTIONS
# =====================================================

@app.route("/captions", methods=["POST"])
def receive_captions():

    global meeting_active

    if not meeting_active:
        return jsonify({"status": "meeting ended"}), 403

    text = request.json.get("text", "")

    captions_log.append(text)

    captions_col.insert_one({
        "text": text,
        "time": datetime.now()
    })

    tasks = detect_tasks(text)

    for t in tasks:

        title = f"{t['user']}: {t['task']}"

        if not tasks_col.find_one({"task": title}):

            tasks_col.insert_one({
                "task": title,
                "created": datetime.now()
            })

            create_trello_task(
                t["user"],
                t["task"],
                t["priority"]
            )

    return jsonify({"status": "caption stored"})


# =====================================================
# LIVE CAPTIONS
# =====================================================

@app.route("/live-captions", methods=["GET"])
def live_captions():

    captions = list(
        captions_col.find({}, {"_id": 0}).sort("time", 1)
    )

    return jsonify(captions)




def clean_sentences(text):
    sentences = re.split(r'[.?!]', text)
    cleaned = []
    seen = set()

    for s in sentences:
        s = " ".join(s.lower().strip().split())
        if len(s) < 5:
            continue
        if s not in seen:
            seen.add(s)
            cleaned.append(s)

    return cleaned


def generate_pdf():

    captions = list(captions_col.find().sort("time", 1))
    if not captions:
        return None

    transcript = " ".join([c["text"] for c in captions])

    lines = clean_sentences(transcript)

   
    tasks = []
    for line in lines:
        tasks.extend(detect_tasks(line))

    tasks = deduplicate_tasks(tasks)

    now = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    output_dir = os.path.join(os.getcwd(), "mom_pdfs")
    os.makedirs(output_dir, exist_ok=True)

    pdf_filename = os.path.join(output_dir, f"MoM_{now}.pdf")

    doc = SimpleDocTemplate(pdf_filename, pagesize=A4)
    styles = getSampleStyleSheet()
    story = []

    story.append(Paragraph("Minutes of Meeting", styles["Title"]))
    story.append(Spacer(1, 15))

    story.append(Paragraph("Meeting Details", styles["Heading2"]))
    story.append(Paragraph(f"Date: {datetime.now()}", styles["Normal"]))
    story.append(Paragraph("Platform: Google Meet", styles["Normal"]))
    story.append(Spacer(1, 15))

    story.append(Paragraph("Discussion Summary", styles["Heading2"]))
    for line in lines[-15:]:
        story.append(Paragraph(f"• {line}", styles["Normal"]))

    story.append(Spacer(1, 20))

    story.append(Paragraph("Action Items", styles["Heading2"]))

    if tasks:
        data = [["Task", "Person", "Deadline", "Status"]]

        for t in tasks:
            data.append([
                t["task"],
                t["user"],
                "TBD",
                "Pending"
            ])

        table = Table(data)
        table.setStyle(TableStyle([('GRID', (0,0), (-1,-1), 1, colors.black)]))

        story.append(table)
    else:
        story.append(Paragraph("No tasks found", styles["Normal"]))

    doc.build(story)

    return pdf_filename


@app.route("/end-meeting", methods=["POST"])
def end_meeting():

    global meeting_active
    meeting_active = False

    pdf = generate_pdf()

    if not pdf:
        return jsonify({"error": "No captions available"}), 400

    return send_file(
        pdf,
        mimetype="application/pdf",
        as_attachment=True,
        download_name="Minutes_of_Meeting.pdf"
    )



@app.route("/reset-meeting", methods=["POST"])
def reset_meeting():

    global captions_log, created_tasks, meeting_active

    captions_log = []
    created_tasks = set()
    meeting_active = True

    captions_col.delete_many({})
    tasks_col.delete_many({})

    return jsonify({"status": "Meeting reset"})

@app.route("/start-meeting", methods=["POST"])
def start_meeting():
    global meeting_active
    meeting_active = True
    print("🟢 Meeting started")
    return jsonify({"status": "started"})


if __name__ == "__main__":

    print("🚀 Server running at http://localhost:5000")

    app.run(port=5000, debug=True)

