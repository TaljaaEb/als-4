import random
import time
from datetime import datetime

# === Task and Person Pools ===
tasks = [
    {"id": "i0010", "desc": "Assisting trades"},
    {"id": "i0011", "desc": "Cleaning"},
    {"id": "i0012", "desc": "Daily reporting"},
    {"id": "i0013", "desc": "Drain clearing"},
    {"id": "i0014", "desc": "Drywall work"},
    {"id": "i0015", "desc": "Excavation"},
    {"id": "i0016", "desc": "Finishing tasks"},
    {"id": "i0017", "desc": "Electrical fixtures"},
    {"id": "i0018", "desc": "Plumbing fixtures"},
    {"id": "i0019", "desc": "Flooring"},
    {"id": "i0020", "desc": "Formwork stripping"},
    {"id": "i0021", "desc": "Formwork"},
    {"id": "i0022", "desc": "Framing work"}
]

# 225 sequential person IDs
persons = [f"P100030{n:04d}" for n in range(2901, 3574, 3)]

# === Simulation Data Structures ===
task_stack = []
person_stack = []
assignments = []

# === Helper Functions ===
def log(msg):
    timestamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{timestamp}] {msg}")

def taskmaster_push():
    t = random.choice(tasks)
    task_stack.append(t)
    log(f"🤖 TaskMaster: 'Adding task {t['id']} ({t['desc']}) to the stack!'")

def assigner_push():
    p = random.choice(persons)
    person_stack.append(p)
    log(f"🤖 Assigner: 'Fine, I’ll add person {p} to the stack then!'")

def argue_about_match(task, person):
    # simulate argument outcome randomly
    moods = [
        f"TaskMaster: '{task['desc']} needs real skill — {person} might mess it up!'",
        f"Assigner: 'You underestimate {person}, they’re perfect for {task['id']}!'",
        f"TaskMaster: 'This one’s too tough for them!'",
        f"Assigner: 'Stop whining, they’ll manage just fine!'",
        f"TaskMaster: 'Okay, okay, let’s assign and move on…'"
    ]
    log(random.choice(moods))

def match_if_possible():
    if task_stack and person_stack:
        t = task_stack.pop()
        p = person_stack.pop()
        argue_about_match(t, p)
        assignments.append((p, t))
        log(f"⚡ MATCHED → {p} ⇄ {t['id']} ({t['desc']})\n")

# === Main Simulation ===
def simulate(rounds=15, delay=0.8):
    log("=== Simulation Started ===\n")
    for i in range(rounds):
        if random.random() < 0.5:
            taskmaster_push()
        else:
            assigner_push()

        # Chance for random argument before matching
        if random.random() < 0.3:
            log("🤖 TaskMaster: 'You’re too slow!'")
            log("🤖 Assigner: 'You’re too picky!'")

        match_if_possible()
        time.sleep(delay)

    log("\n=== Simulation Complete ===")
    log(f"Total Assignments: {len(assignments)}")
    for person, task in assignments:
        log(f"✅ {person} → {task['id']} ({task['desc']})")

# === Run the Simulation ===
if __name__ == "__main__":
    simulate(rounds=20, delay=1.0)
