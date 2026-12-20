"""Local persistence, with optional DynamoDB and S3 backing."""
import json
import os
import sqlite3
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)
TABLE = os.getenv("ANDAAZ_DYNAMODB_TABLE", "")
BUCKET = os.getenv("ANDAAZ_S3_BUCKET", "")
EXPECTED_BUCKET_OWNER = os.getenv("ANDAAZ_S3_EXPECTED_BUCKET_OWNER", "")
REGION = os.getenv("AWS_REGION", "ap-south-1")


class Store:
    def __init__(self):
        self.table = boto3.resource("dynamodb", region_name=REGION).Table(TABLE) if TABLE else None
        self.s3 = boto3.client("s3", region_name=REGION) if BUCKET else None
        if not self.table:
            with self.connect() as db:
                db.execute("CREATE TABLE IF NOT EXISTS items (pk TEXT PRIMARY KEY, data TEXT NOT NULL)")

    def connect(self):
        return sqlite3.connect(DATA / "kitchen.sqlite3", timeout=20)

    def get(self, key):
        if self.table:
            item = self.table.get_item(Key={"pk": key}).get("Item")
            return json.loads(item["data"]) if item else None
        with self.connect() as db:
            row = db.execute("SELECT data FROM items WHERE pk = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, key, value):
        serialized = json.dumps(value, ensure_ascii=False)
        if self.table:
            self.table.put_item(Item={"pk": key, "data": serialized})
        else:
            with self.connect() as db:
                db.execute("INSERT OR REPLACE INTO items (pk, data) VALUES (?, ?)", (key, serialized))

    def list(self, prefix):
        if self.table:
            items, params = [], {}
            while True:
                response = self.table.scan(**params)
                items.extend((item["pk"], json.loads(item["data"])) for item in response.get("Items", [])
                             if item["pk"].startswith(prefix))
                if "LastEvaluatedKey" not in response:
                    return items
                params["ExclusiveStartKey"] = response["LastEvaluatedKey"]
        with self.connect() as db:
            rows = db.execute("SELECT pk, data FROM items WHERE pk LIKE ?", (prefix + "%",)).fetchall()
        return [(key, json.loads(data)) for key, data in rows]

    def save_media(self, key, content, content_type):
        path = DATA / "media" / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        if self.s3:
            params = {"Bucket": BUCKET, "Key": key, "Body": content, "ContentType": content_type}
            if EXPECTED_BUCKET_OWNER:
                params["ExpectedBucketOwner"] = EXPECTED_BUCKET_OWNER
            self.s3.put_object(**params)
        return "/api/media/" + key

    def read_media(self, key):
        path = DATA / "media" / key
        if not path.resolve().is_relative_to((DATA / "media").resolve()):
            raise FileNotFoundError()
        if path.exists():
            return path.read_bytes()
        if self.s3:
            params = {"Bucket": BUCKET, "Key": key}
            if EXPECTED_BUCKET_OWNER:
                params["ExpectedBucketOwner"] = EXPECTED_BUCKET_OWNER
            return self.s3.get_object(**params)["Body"].read()
        raise FileNotFoundError()


store = Store()


def seed():
    recipes = json.loads((ROOT / "starter_recipes.json").read_text(encoding="utf-8"))
    for index, recipe in enumerate(recipes):
        key = "recipe#" + recipe["id"]
        if store.get(key) is None:
            recipe["order"] = index
            store.put(key, recipe)
