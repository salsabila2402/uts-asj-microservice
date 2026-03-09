import os
import re
import time
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import create_engine, Column, Integer, String
from sqlalchemy.orm import declarative_base, sessionmaker
from minio import Minio

# ======================

# ENV

# ======================

DB_USER = os.getenv("POSTGRES_USER")
DB_PASS = os.getenv("POSTGRES_PASSWORD")
DB_NAME = os.getenv("POSTGRES_DB")
DB_HOST = os.getenv("DB_HOST")

MINIO_HOST = os.getenv("MINIO_HOST")
MINIO_PORT = os.getenv("MINIO_PORT")

DATABASE_URL = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:5432/{DB_NAME}"

# ======================

# DATABASE

# ======================

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String)
    email = Column(String)
    photo_filename = Column(String)

# tunggu postgres ready

for i in range(10):
    try:
        Base.metadata.create_all(bind=engine)
        break
    except Exception as e:
        print("Waiting database...", e)
        time.sleep(3)

# ======================

# FASTAPI

# ======================

app = FastAPI()

app.add_middleware(
CORSMiddleware,
allow_origins=["*"],
allow_credentials=True,
allow_methods=["*"],
allow_headers=["*"],
)

# ======================

# MINIO

# ======================

minio_client = Minio(
f"{MINIO_HOST}:{MINIO_PORT}",
access_key=os.getenv("MINIO_ROOT_USER"),
secret_key=os.getenv("MINIO_ROOT_PASSWORD"),
secure=False
)

BUCKET = "photos"

try:
    if not minio_client.bucket_exists(BUCKET):
        minio_client.make_bucket(BUCKET)
    # Set public read policy untuk bucket
    policy = '''{
        "Version":"2012-10-17",
        "Statement":[{
            "Effect":"Allow",
            "Principal":{"AWS":["*"]},
            "Action":["s3:GetObject"],
            "Resource":["arn:aws:s3:::photos/*"]
        }]
    }'''
    minio_client.set_bucket_policy(BUCKET, policy)
except Exception as e:
    print("MinIO setup error:", e)

# ======================

# UTIL

# ======================

def validate_email(email):
    pattern = r"^[\w.-]+@[\w.-]+.\w+$"
    return re.match(pattern, email)

# ======================

# ROUTES

# ======================

@app.get("/")
def root():
    return {"message": "API running"}

@app.post("/users")
async def create_user(
    name: str = Form(...),
    email: str = Form(...),
    photo: UploadFile = File(...)
):
    if not validate_email(email):
        raise HTTPException(status_code=400, detail="Invalid email")

    filename = photo.filename

    minio_client.put_object(
        BUCKET,
        filename,
        photo.file,
        length=-1,
        part_size=10 * 1024 * 1024
    )

    db = SessionLocal()
    user = User(name=name, email=email, photo_filename=filename)

    db.add(user)
    db.commit()
    db.refresh(user)
    db.close()

    return {"id": user.id, "name": user.name, "email": user.email, "photo_url": f"/photos/{filename}"}

@app.get("/users")
def get_users():
    db = SessionLocal()
    users = db.query(User).all()
    db.close()

    return [{"id": u.id, "name": u.name, "email": u.email, "photo_url": f"/photos/{u.photo_filename}"} for u in users]


@app.get("/users/{user_id}")
def get_user(user_id: int):
    db = SessionLocal()
    user = db.query(User).filter(User.id == user_id).first()
    db.close()

    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    return {"id": user.id, "name": user.name, "email": user.email, "photo_url": f"/photos/{user.photo_filename}"}


@app.delete("/users/{user_id}")
def delete_user(user_id: int):
    db = SessionLocal()
    user = db.query(User).filter(User.id == user_id).first()

    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    filename = user.photo_filename

    try:
        minio_client.remove_object(BUCKET, filename)
    except:
        pass

    db.delete(user)
    db.commit()
    db.close()

    return {"message": "User deleted"}


@app.get("/photos/{filename}")
def get_photo(filename: str):
    try:
        obj = minio_client.get_object(BUCKET, filename)
        return Response(content=obj.read(), media_type="image/png")
    except:
        raise HTTPException(status_code=404, detail="Photo not found")

