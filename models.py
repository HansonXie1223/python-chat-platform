from datetime import datetime

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash


db = SQLAlchemy()


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(20), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    sent_messages = db.relationship(
        "Message",
        foreign_keys="Message.sender_id",
        back_populates="sender",
    )
    received_messages = db.relationship(
        "Message",
        foreign_keys="Message.receiver_id",
        back_populates="receiver",
    )
    uploaded_files = db.relationship("SharedFile", back_populates="uploader")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f"<User {self.username}>"


class SharedFile(db.Model):
    __tablename__ = "shared_files"

    id = db.Column(db.Integer, primary_key=True)
    original_name = db.Column(db.String(255), nullable=False)
    stored_name = db.Column(db.String(255), unique=True, nullable=False)
    size = db.Column(db.Integer, nullable=False, default=0)
    uploader_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    uploaded_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    uploader = db.relationship("User", back_populates="uploaded_files")
    message = db.relationship("Message", back_populates="file", uselist=False)

    def __repr__(self):
        return f"<SharedFile {self.original_name}>"


class Message(db.Model):
    __tablename__ = "messages"

    id = db.Column(db.Integer, primary_key=True)
    content = db.Column(db.Text, nullable=False, default="")
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    # receiver_id 为 NULL 表示公屏消息，否则表示私聊消息。
    receiver_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    # 一条消息最多附带一个文件；一个文件也只能被一条消息使用。
    file_id = db.Column(
        db.Integer,
        db.ForeignKey("shared_files.id"),
        nullable=True,
        unique=True,
    )
    timestamp = db.Column(db.DateTime, nullable=False, default=datetime.now, index=True)
    # 仅私聊消息使用：接收者读过的时间，NULL 表示未读。
    read_at = db.Column(db.DateTime, nullable=True)

    sender = db.relationship(
        "User",
        foreign_keys=[sender_id],
        back_populates="sent_messages",
    )
    receiver = db.relationship(
        "User",
        foreign_keys=[receiver_id],
        back_populates="received_messages",
    )
    file = db.relationship("SharedFile", back_populates="message")

    def __repr__(self):
        return f"<Message {self.id} from {self.sender_id}>"
