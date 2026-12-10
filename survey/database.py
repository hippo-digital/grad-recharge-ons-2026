import os
from dotenv import load_dotenv
from pymongo import MongoClient

# Load environment variables from .env
load_dotenv()

# Read the MongoDB connection string
uri = os.getenv("MONGODB_URI")

# Stop if the connection string is missing
if not uri:
    raise ValueError("MONGODB_URI is missing. Check your .env file.")

# Connect to MongoDB Atlas
client = MongoClient(uri)


def connect_to_mongodb():
    try:
        client.admin.command("ping")
        print("Connected successfully to MongoDB!")

        # The same database as survey state and draft answers.
        db = client[os.getenv("MONGODB_DATABASE", "ons_wellbeing_survey")]
        return db

    except Exception as e:
        print("MongoDB connection error:", e)
        raise
