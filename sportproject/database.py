from pymongo import MongoClient

# client = MongoClient("mongodb://localhost:27017/")

# db = client["user_database"]

# users_collection = db["users"]

# print("Successfully!")



import os
from dotenv import load_dotenv

load_dotenv()

client = MongoClient(os.getenv("MONGODB_URI"))

db = client["user_database"]

users_collection = db["users"]

roles_collection = db["roles"]

user_roles_collection = db["user_roles"]

permissions_collection = db["permissions"]

role_permissions_collection = db["role_permissions"]

venues_collection = db["venues"]

print("MongoDB Atlas Connected Successfully!")