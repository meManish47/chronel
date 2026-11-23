import psycopg2
import os
from dotenv import load_dotenv, find_dotenv

load_dotenv(find_dotenv())

def get_connection():
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise ValueError("DATABASE_URL is not set.")
    if "supabase.co" in db_url or "pooler.supabase.com" in db_url:
        return psycopg2.connect(db_url, sslmode="require")
    return psycopg2.connect(db_url)
