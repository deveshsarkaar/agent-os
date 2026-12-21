"""Per-agent voice profiles: gender, Gemini voice and public payloads.

One place decides which prebuilt Gemini TTS voice an agent speaks with.
The choice is stable for a name, always belongs to the agent's gender pool,
and can be changed from the dashboard through PATCH /api/agents/{id}/voice.
"""
from __future__ import annotations

from typing import Any, Dict, Tuple

VOICE_OPTIONS: Dict[str, Tuple[str, ...]] = {
    "male": ("Puck", "Charon", "Fenrir", "Orus"),
    "female": ("Kore", "Aoede", "Leda", "Zephyr"),
}
DEFAULT_VOICE = {"male": "Puck", "female": "Kore"}
DEFAULT_GENDER = "female"

# Explicit first names keep the inference readable and predictable. Pack
# entries may always pass gender explicitly and override this table.
FEMALE_NAMES = {
    "aarti", "aditi", "aisha", "anjali", "ananya", "anika", "anushka",
    "archana", "asha", "ayesha", "bhavna", "chhaya", "deepika", "despina",
    "dia", "divya", "farah", "gita", "isha", "ishita", "kajal", "kavya",
    "kiara", "komala", "komal", "lakshmi", "lata", "madhuri", "mahima",
    "mamta", "manisha", "maya", "meenakshi", "meera", "monika", "muskaan",
    "nandini", "neelam", "neha", "nia", "nisha", "nikita", "pallavi",
    "payal", "pooja", "poonam", "preeti", "priya", "priyanka", "radhika",
    "rekha", "rhea", "riya", "ritu", "ritika", "roohi", "ruchi", "rupali",
    "sana", "sanya", "sapna", "sarita", "saraswati", "shilpa", "shreya",
    "shweta", "simran", "sita", "sneha", "sonal", "sonali", "sonia",
    "sushma", "swati", "tanvi", "tina", "trisha", "usha", "vandana",
    "zara", "zoya",
}
MALE_NAMES = {
    "aarav", "abhishek", "aditya", "advait", "ajay", "akash", "akshay",
    "amit", "anil", "ankit", "arjun", "ashish", "atharv", "balram",
    "charan", "deepak", "dev", "dharam", "dhruv", "dinesh", "gaurav",
    "gopal", "harsh", "hitesh", "ishaan", "jitendra", "kabir", "karan",
    "kaushal", "krishna", "kunal", "mahesh", "manish", "manoj", "mohan",
    "mohit", "mukesh", "naresh", "nikhil", "nitin", "pankaj", "pradeep",
    "pranav", "prateek", "raghav", "rahul", "raj", "rakesh", "ram",
    "ramesh", "ravi", "reyansh", "rishabh", "rohan", "rohit", "sachin",
    "sameer", "sandeep", "sanjay", "shankar", "shivam", "shyam", "sohan",
    "siddharth", "suresh", "sunil", "tarun", "uday", "varun", "veer",
    "vihaan", "vijay", "vikram", "vinod", "vivaan", "yash", "yuvraj",
}


def normalize_gender(value: str) -> str:
    text = (value or "").strip().lower()
    return text if text in VOICE_OPTIONS else ""


def infer_gender(name: str) -> str:
    text = (name or "").strip().lower()
    first = text.split()[0] if text else ""
    if first in FEMALE_NAMES:
        return "female"
    if first in MALE_NAMES:
        return "male"
    # Light fallback for names not listed yet; explicit pack data wins.
    if first.endswith(("a", "i", "ee", "ya")):
        return "female"
    return "male"


def pick_voice(name: str, gender: str) -> str:
    pool = VOICE_OPTIONS.get(normalize_gender(gender) or DEFAULT_GENDER,
                            VOICE_OPTIONS[DEFAULT_GENDER])
    key = (name or "").strip().lower()
    return pool[sum(ord(ch) for ch in key) % len(pool)]


def resolve_voice_profile(name: str, gender: str = "",
                          voice: str = "") -> Tuple[str, str]:
    """Return a valid (gender, voice) pair, repairing stale or mismatched data."""
    chosen_gender = normalize_gender(gender) or infer_gender(name)
    pool = VOICE_OPTIONS[chosen_gender]
    chosen_voice = (voice or "").strip()
    if chosen_voice not in pool:
        chosen_voice = pick_voice(name, chosen_gender)
    return chosen_gender, chosen_voice


def voice_fields(name: str, gender: str = "", voice: str = "") -> Dict[str, str]:
    chosen_gender, chosen_voice = resolve_voice_profile(name, gender, voice)
    return {"gender": chosen_gender, "voice": chosen_voice}


def public_profile(agent_id: int, name: str, role: str, department: str,
                   gender: str = "", voice: str = "") -> Dict[str, Any]:
    chosen_gender, chosen_voice = resolve_voice_profile(name, gender, voice)
    return {
        "agent_id": agent_id,
        "name": name,
        "role": role,
        "department": department,
        "gender": chosen_gender,
        "voice": chosen_voice,
        "options": {key: list(values) for key, values in VOICE_OPTIONS.items()},
        "label": "Male voice" if chosen_gender == "male" else "Female voice",
    }
