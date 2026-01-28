from fastapi import HTTPException
from bson import ObjectId
from models.root_model import Root


def get_root_service():
    return [
        Root(message="Hello from root service!"),
        Root(message="This is another root message.")
    ]
