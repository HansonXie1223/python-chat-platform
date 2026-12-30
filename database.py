from datetime import datetime

from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError

from models import Message, User, db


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
