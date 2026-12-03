from survey.database import connect_to_mongodb

db = connect_to_mongodb()

print("Database:", db.name)


from dotenv import load_dotenv
import os

load_dotenv()

print("Found connection string:", bool(os.getenv("MONGODB_URI")))
