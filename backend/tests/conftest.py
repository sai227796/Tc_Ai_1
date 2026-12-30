"""Select a disposable database before importing any application modules."""
import os

os.environ["DATABASE_URL"] = "sqlite:///test-trust.db"
os.environ["SEMANTICS"] = "0"
os.environ["GEMINI_API_KEY"] = ""
