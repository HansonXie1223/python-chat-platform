from datetime import datetime

from sqlalchemy import and_, func, inspect, or_, text
from sqlalchemy.exc import IntegrityError

from models import Message, User, db


def ensure_read_at_column():
    """给旧数据库补上 messages.read_at 列（db.create_all 不会修改已存在的表）。"""
    if "read_at" in {column["name"] for column in inspect(db.engine).get_columns("messages")}:
        return

    with db.engine.begin() as connection:
        connection.execute(text("ALTER TABLE messages ADD COLUMN read_at DATETIME"))
        # 升级前的历史私聊视为已读，避免老消息突然全部变成未读。
        connection.execute(
            text("UPDATE messages SET read_at = timestamp WHERE receiver_id IS NOT NULL")
        )


def create_user(username, password):
    """创建用户；用户名已经存在时返回 None。"""
    if User.query.filter_by(username=username).first() is not None:
        return None

    user = User(username=username)
    user.set_password(password)
    db.session.add(user)
    try:
        db.session.commit()
    except IntegrityError:
        # 两个请求同时注册同一个用户名时，由数据库唯一约束兜底。
        db.session.rollback()
        return None
    return user


def verify_user(username, password):
    """校验用户名和密码，成功时返回用户对象。"""
    user = User.query.filter_by(username=username).first()
    if user is not None and user.check_password(password):
        return user
    return None


def get_user_by_id(user_id):
    return db.session.get(User, user_id)


def get_all_users(exclude_user_id=None):
    query = User.query
    if exclude_user_id is not None:
        query = query.filter(User.id != exclude_user_id)
    return query.order_by(User.username.asc()).all()


def save_message(sender_id, content, receiver_id=None, file_id=None):
    """保存消息。receiver_id 为 None 时保存为公屏消息。"""
    message = Message(
        content=content,
        sender_id=sender_id,
        receiver_id=receiver_id,
        file_id=file_id,
        timestamp=datetime.now(),
    )
    db.session.add(message)
    db.session.commit()
    return message


def get_public_messages(limit=100):
    """返回最近 limit 条公屏消息，按时间从旧到新排列。"""
    rows = (
        Message.query
        .filter(Message.receiver_id.is_(None))
        .order_by(Message.timestamp.desc(), Message.id.desc())
        .limit(limit)
        .all()
    )
    return list(reversed(rows))


def get_private_messages(user1_id, user2_id, limit=100):
    """返回两个用户之间最近 limit 条私聊消息，按时间从旧到新排列。"""
    rows = (
        Message.query
        .filter(
            or_(
                and_(Message.sender_id == user1_id, Message.receiver_id == user2_id),
                and_(Message.sender_id == user2_id, Message.receiver_id == user1_id),
            )
        )
        .order_by(Message.timestamp.desc(), Message.id.desc())
        .limit(limit)
        .all()
    )
    return list(reversed(rows))


def get_unread_counts(user_id):
    """返回 {发送者 id: 未读条数}，只统计别人发给我的私聊消息。"""
    rows = (
        db.session.query(Message.sender_id, func.count(Message.id))
        .filter(Message.receiver_id == user_id, Message.read_at.is_(None))
        .group_by(Message.sender_id)
        .all()
    )
    return {sender_id: count for sender_id, count in rows}


def mark_private_messages_read(receiver_id, sender_id):
    """把 sender_id 发给 receiver_id 的未读私聊全部标记为已读，返回标记条数。"""
    updated = (
        Message.query
        .filter(
            Message.receiver_id == receiver_id,
            Message.sender_id == sender_id,
            Message.read_at.is_(None),
        )
        .update({"read_at": datetime.now()}, synchronize_session=False)
    )
    db.session.commit()
    return updated
