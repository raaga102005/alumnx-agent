"""Splits the Knowledge Base and stores it in the vector database. Run after the document changes: python -m scripts.index_kb"""
from app import db, knowledge

db.setup()
parts, new = knowledge.index()
print(f"{parts} parts stored, {new} new or changed.")
