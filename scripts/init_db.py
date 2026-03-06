"""
scripts/init_db.py
Standalone database initialisation script.
Run from the project root: python scripts/init_db.py
"""
import sys
from pathlib import Path

# Add the project root (parent of scripts/) to sys.path so
# "consumer_medical_ai" is importable regardless of cwd.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from consumer_medical_ai.core.database import init_db
from consumer_medical_ai.core.database import SessionLocal
from consumer_medical_ai.core.auth import create_demo_user

if __name__ == "__main__":
    print("Initialising Consumer Medical AI database...")
    init_db()
    db = SessionLocal()
    try:
        create_demo_user(db)
    finally:
        db.close()
    print("Done.")
