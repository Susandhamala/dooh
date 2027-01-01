"""Demo people, boards and ads. Passwords equal the usernames: a prototype on one computer only."""

import io
from datetime import timedelta

from PIL import Image, ImageDraw, ImageFont
from werkzeug.security import generate_password_hash

from . import services
from .db import one, tx

PEOPLE = [("susan", "Susan", "user"), ("dhamala", "Dhamala", "superadmin"),
          *[(f"user{i}", f"User {i}", "user") for i in range(1, 6)]]
BOARDS = [
    ("user1", "Thamel Chowk LED", "digital", "Thamel, Kathmandu", 1280, 720, 4500, "Faces the main walking street. Lit from 7 am to 10 pm."),
    ("user1", "New Road Gate screen", "digital", "New Road, Kathmandu", 1280, 720, 5200, "Above the gate, seen by shoppers from both sides."),
    ("user2", "Lakeside café TV", "digital", "Lakeside, Pokhara", 1280, 720, 1200, "Indoor screen beside the counter."),
    ("user2", "Koteshwor hoarding", "print", "Koteshwor, Kathmandu", 1500, 600, 3000, "Printed board at the ring road junction."),
    ("user3", "Patan Durbar bus stop", "digital", "Patan, Lalitpur", 720, 1280, 1800, "Upright screen inside the shelter."),
    ("user3", "Chitwan highway board", "print", "Bharatpur, Chitwan", 1500, 600, 2200, "Printed board on the highway into town."),
]


def poster(title: str, line: str, back: str, front: str, size=(1280, 720)) -> bytes:
    picture = Image.new("RGB", size, back)
    draw = ImageDraw.Draw(picture)
    w, h = size
    draw.ellipse((w * .62, -h * .25, w * 1.2, h * .8), fill=front)
    scale = min(w, h)
    draw.text((w * .07, h * .42), title, font=ImageFont.load_default(scale * .15), fill="white")
    draw.text((w * .07, h * .66), line, font=ImageFont.load_default(scale * .06), fill="white")
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


def add_people(hashed=generate_password_hash) -> None:
    with tx() as connection:
        for username, name, role in PEOPLE:
            connection.execute("INSERT INTO users (username, name, password, role) VALUES (?,?,?,?)",
                               (username, name, hashed(username), role))


def person(username: str):
    return one("SELECT * FROM users WHERE username = ?", username)


def seed() -> bool:
    """Fill an empty database. Returns False when it already has people."""
    if one("SELECT 1 FROM users"):
        return False
    add_people()
    keys = ("title", "kind", "place", "width", "height", "price", "about")
    boards = [services.add_board(person(owner), dict(zip(keys, map(str, rest)))) for owner, *rest in BOARDS]
    start = services.today()
    for index, user, brand, line, category, back, front, days, approve in [
        (0, "susan", "Himal Coffee", "Fresh roast, every morning", "Food and drink", "#3b2417", "#c9762b", 14, True),
        (0, "user4", "Yak Trail Shoes", "Made for long walks", "Fashion", "#12384a", "#3f8fa8", 20, True),
        (2, "user5", "Fewa Boat Day", "Saturday at the lake", "Event", "#0f4f4a", "#e0a63a", 7, True),
        (4, "susan", "Himal Coffee", "Two minutes from here", "Food and drink", "#4a1f2b", "#d9843b", 10, False),
    ]:
        board = one("SELECT * FROM boards WHERE uid = ?", boards[index])
        form = {"brand": brand, "category": category, "first_day": start.isoformat(),
                "last_day": (start + timedelta(days=days - 1)).isoformat()}
        uid = services.book(person(user), board, form, poster(brand, line, back, front, (board["width"], board["height"])))
        if approve:
            services.decide(one("SELECT * FROM users WHERE id = ?", board["owner_id"]), uid, "approved")
    return True
