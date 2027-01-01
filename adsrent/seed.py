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
    ("user1", "Thamel Chowk LED", "digital", "Thamel, Kathmandu", 1280, 720, 4500, "Faces the main walking street. Lit from 7 am to 10 pm.", "street", 27.7154, 85.3110),
    ("user1", "New Road Gate screen", "digital", "New Road, Kathmandu", 800, 1160, 5200, "On the roof above the gate, seen from both sides of the road.", "rooftop", 27.7037, 85.3137),
    ("user2", "Lakeside café TV", "digital", "Lakeside, Pokhara", 1280, 720, 1200, "On the wall beside the tables. People sit here for about an hour.", "cafe", 28.2096, 83.9571),
    ("user2", "Koteshwor hoarding", "print", "Koteshwor, Kathmandu", 2070, 600, 3000, "Long board at the ring road junction, where traffic waits.", "hoarding", 27.6787, 85.3494),
    ("user3", "Patan Durbar bus stop", "digital", "Patan, Lalitpur", 720, 1280, 1800, "Upright screen at eye level, beside the bench.", "shelter", 27.6727, 85.3250),
    ("user3", "Chitwan highway board", "print", "Bharatpur, Chitwan", 1500, 600, 2200, "On the right as you drive into town.", "highway", 27.6990, 84.4300),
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
    keys = ("title", "kind", "place", "width", "height", "price", "about", "setting", "lat", "lng")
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


def refresh() -> None:
    """Give demo boards from an earlier version their place on the map. A board keeps its size once it has ads."""
    for _, title, _, _, width, height, _, about, setting, lat, lng in BOARDS:
        board = one("SELECT * FROM boards WHERE title = ? AND setting = ''", title)
        if board:
            with tx() as connection:
                connection.execute("UPDATE boards SET about = ?, setting = ?, lat = ?, lng = ? WHERE id = ?",
                                   (about, setting, lat, lng, board["id"]))
                if not one("SELECT 1 FROM ads WHERE board_id = ?", board["id"]):
                    connection.execute("UPDATE boards SET width = ?, height = ? WHERE id = ?", (width, height, board["id"]))
