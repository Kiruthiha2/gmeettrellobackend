from pymongo import MongoClient
import os

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")

client = MongoClient(MONGO_URI)
db = client["gmeet_trello"]

users_col = db["users"]
tasks_col = db["tasks"]
meetings_col = db["meetings"]
events_col = db["events"]
captions_col = db["captions"]