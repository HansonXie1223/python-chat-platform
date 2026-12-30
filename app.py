import os
import re
import threading
import uuid
from pathlib import Path
from urllib.parse import urljoin, urlparse

from flask import (
    Flask,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_login import (
    LoginManager,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from flask_socketio import SocketIO, emit, join_room

from config import Config
from database import (
    create_user,
    ensure_read_at_column,
    get_all_users,
    get_private_messages,
    get_public_messages,
    get_unread_counts,
    mark_private_messages_read,
    save_message,
    verify_user,
)
from models import Message, SharedFile, User, db


MAX_MESSAGE_LENGTH = 2000
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fff]{3,20}$")
USER_ROOM_PREFIX = "user_"

app = Flask(__name__)
app.config.from_object(Config)
app.json.ensure_ascii = False

UPLOAD_DIR = Path(app.config["UPLOAD_FOLDER"]).resolve()
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

db.init_app(app)

# 使用 threading 模式，不依赖 eventlet/gevent，在 Python 3.14 上也能直接运行。
# 对学习项目和小规模局域网聊天来说足够用。
socketio = SocketIO(app, async_mode="threading", manage_session=True)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"
login_manager.login_message = "请先登录后再继续操作。"
login_manager.login_message_category = "info"
login_manager.session_protection = "basic"


@login_manager.user_loader
def load_user(user_id):
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


@login_manager.unauthorized_handler
def unauthorized():
    # 接口请求返回 JSON，避免前端 fetch 收到一整页登录 HTML。
    if request.path.startswith("/api/"):
        return jsonify({"error": "请先登录"}), 401
    return redirect(url_for("login", next=request.path))


with app.app_context():
    db.create_all()
    ensure_read_at_column()


# ---------------------------------------------------------------------------
# 在线状态：内存里记录每个用户当前有几个 Socket.IO 连接
# ---------------------------------------------------------------------------
online_connections = {}
sid_to_user = {}
presence_lock = threading.Lock()


def user_room(user_id):
    return f"{USER_ROOM_PREFIX}{user_id}"


def get_online_user_ids():
    with presence_lock:
        return set(online_connections)


def mark_online(user_id, sid):
    with presence_lock:
        was_online = bool(online_connections.get(user_id))
        online_connections.setdefault(user_id, set()).add(sid)
        sid_to_user[sid] = user_id

    if not was_online:
        socketio.emit("presence", {"user_id": user_id, "online": True})


def mark_offline(sid):
    went_offline = False
    user_id = None

    with presence_lock:
        user_id = sid_to_user.pop(sid, None)
        if user_id is None:
            return

        sids = online_connections.get(user_id)
        if sids is not None:
            sids.discard(sid)
            if not sids:
                online_connections.pop(user_id, None)
                went_offline = True

    if went_offline:
        socketio.emit("presence", {"user_id": user_id, "online": False})


# ---------------------------------------------------------------------------
# 通用工具函数
# ---------------------------------------------------------------------------
def is_safe_next_url(target):
    """只允许跳转到本站地址，防止开放重定向漏洞。"""
    if not target:
        return False
    host = urlparse(request.host_url)
    test = urlparse(urljoin(request.host_url, target))
    return test.scheme in ("http", "https") and test.netloc == host.netloc


def format_file_size(size):
    size = int(size or 0)
    if size < 1024:
        return f"{size} B"

    value = float(size)
    for unit in ("KB", "MB", "GB"):
        value /= 1024
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}"
    return f"{size} B"


def serialize_file(shared_file):
    return {
        "id": shared_file.id,
        "name": shared_file.original_name,
        "url": f"/files/{shared_file.id}",
        "size": shared_file.size,
        "size_text": format_file_size(shared_file.size),
    }


def serialize_message(message, direction=None):
    payload = {
        "id": message.id,
        "content": message.content,
        "sender_id": message.sender_id,
        "sender_name": message.sender.username,
        "receiver_id": message.receiver_id,
        "timestamp": message.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
        "file": serialize_file(message.file) if message.file is not None else None,
    }
    if direction is not None:
        payload["direction"] = direction
    return payload


def normalize_text(value):
    if not isinstance(value, str):
        return None
    return value.replace("\x00", "").strip()


def parse_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def display_filename(raw_name):
    """保留用户原始文件名用于展示和下载，但去掉路径和控制字符。"""
    name = (raw_name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = "".join(ch for ch in name if ch >= " " and ch != "\x7f")
    return name[:255] or "未命名文件"


def emit_chat_error(message):
    emit("chat_error", {"message": message})


def unread_payload(user_id):
    counts = get_unread_counts(user_id)
    return {"counts": counts, "total": sum(counts.values())}


def emit_unread_update(user_id):
    # 发给该用户的所有连接，多个标签页的未读数保持一致。
    socketio.emit("unread_update", unread_payload(user_id), to=user_room(user_id))


@app.template_filter("filesize")
def filesize_filter(size):
    return format_file_size(size)


# ---------------------------------------------------------------------------
# 页面路由
# ---------------------------------------------------------------------------
@app.get("/")
def index():
    messages = get_public_messages(limit=100)

    users = []
    online_ids = set()
    unread_counts = {}
    if current_user.is_authenticated:
        online_ids = get_online_user_ids()
        unread_counts = get_unread_counts(current_user.id)
        users = get_all_users(exclude_user_id=current_user.id)
        users.sort(key=lambda user: (0 if user.id in online_ids else 1, user.username.lower()))

    return render_template(
        "index.html",
        messages=messages,
        users=users,
        online_ids=online_ids,
        unread_counts=unread_counts,
        unread_total=sum(unread_counts.values()),
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    username = ""
    error = None

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if not USERNAME_PATTERN.fullmatch(username):
            error = "用户名需为 3～20 位，只能包含中文、字母、数字和下划线。"
        elif len(password) < 6:
            error = "密码至少需要 6 位。"
        elif len(password) > 128:
            error = "密码不能超过 128 位。"
        elif password != confirm_password:
            error = "两次输入的密码不一致。"
        else:
            user = create_user(username, password)
            if user is None:
                error = "这个用户名已经被使用了，请换一个。"
            else:
                # 注册成功后直接登录；这里不勾选“记住我”。
                login_user(user, remember=False)
                return redirect(url_for("index"))

    return render_template("register.html", error=error, username=username)


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    error = None
    username = ""
    next_url = request.values.get("next", "")
    if not is_safe_next_url(next_url):
        next_url = ""

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        remember = request.form.get("remember") is not None

        user = verify_user(username, password)
        if user is None:
            error = "用户名或密码错误。"
        else:
            # remember=True 时 Flask-Login 会写入 remember_token Cookie。
            # 浏览器关闭后再次打开，只要 Cookie 未过期，就能自动恢复登录。
            login_user(user, remember=remember)
            return redirect(next_url or url_for("index"))

    return render_template(
        "login.html",
        error=error,
        username=username,
        next_url=next_url,
    )


@app.get("/logout")
def logout():
    # 不要在这里调用 session.clear()！
    # logout_user() 会写入 session["_remember"] = "clear"，Flask-Login
    # 在响应阶段根据这个标记删除 remember_token Cookie。清空 session
    # 会把该标记一起删掉，导致勾选过“记住我”的用户退出后又被自动登录。
    logout_user()
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# 文件上传、下载
# ---------------------------------------------------------------------------
@app.post("/api/upload")
@login_required
def upload_file():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        return jsonify({"error": "请选择要上传的文件。"}), 400

    original_name = display_filename(uploaded.filename)
    if "." not in original_name:
        return jsonify({"error": "不支持没有扩展名的文件。"}), 400

    extension = original_name.rsplit(".", 1)[1].lower()
    if extension not in app.config["ALLOWED_EXTENSIONS"]:
        return jsonify({"error": f"不支持 .{extension} 类型的文件。"}), 400

    # 服务器保存时使用随机文件名，避免重名和路径穿越。
    stored_name = f"{uuid.uuid4().hex}.{extension}"
    destination = UPLOAD_DIR / stored_name

    try:
        uploaded.save(destination)
        size = destination.stat().st_size
        shared_file = SharedFile(
            original_name=original_name,
            stored_name=stored_name,
            size=size,
            uploader_id=current_user.id,
        )
        db.session.add(shared_file)
        db.session.commit()
    except Exception:
        db.session.rollback()
        destination.unlink(missing_ok=True)
        app.logger.exception("文件保存失败")
        return jsonify({"error": "文件保存失败，请稍后重试。"}), 500

    return jsonify({"success": True, "file": serialize_file(shared_file)}), 201


@app.get("/files/<int:file_id>")
def download_file(file_id):
    shared_file = db.session.get(SharedFile, file_id)
    if shared_file is None:
        abort(404)

    message = Message.query.filter_by(file_id=shared_file.id).first()
    if message is None:
        # 上传了但还没有作为聊天消息发送的文件不对外公开。
        abort(404)

    # 私聊文件只有发送者和接收者可以下载；公屏文件所有人可下载。
    if message.receiver_id is not None:
        if (
            not current_user.is_authenticated
            or current_user.id not in (message.sender_id, message.receiver_id)
        ):
            abort(403)

    return send_from_directory(
        str(UPLOAD_DIR),
        shared_file.stored_name,
        as_attachment=True,
        download_name=shared_file.original_name,
        max_age=0,
    )


# ---------------------------------------------------------------------------
# JSON 接口
# ---------------------------------------------------------------------------
@app.get("/api/users")
@login_required
def api_users():
    online_ids = get_online_user_ids()
    users = get_all_users(exclude_user_id=current_user.id)
    users.sort(key=lambda user: (0 if user.id in online_ids else 1, user.username.lower()))
    return jsonify(
        [
            {"id": user.id, "username": user.username, "online": user.id in online_ids}
            for user in users
        ]
    )


@app.get("/api/private_messages/<int:user_id>")
@login_required
def api_private_messages(user_id):
    if user_id == current_user.id:
        return jsonify({"error": "不能和自己私聊。"}), 400

    other_user = db.session.get(User, user_id)
    if other_user is None:
        return jsonify({"error": "用户不存在。"}), 404

    messages = get_private_messages(current_user.id, other_user.id)
    payload = []
    for message in messages:
        direction = "outgoing" if message.sender_id == current_user.id else "incoming"
        payload.append(serialize_message(message, direction=direction))
    return jsonify(payload)


@app.get("/api/keepalive")
@login_required
def keepalive():
    return jsonify({"ok": True})


@app.get("/api/unread")
@login_required
def api_unread():
    return jsonify(unread_payload(current_user.id))


@app.post("/api/private_messages/<int:user_id>/read")
@login_required
def api_mark_private_read(user_id):
    if user_id == current_user.id:
        return jsonify({"error": "不能和自己私聊。"}), 400
    if db.session.get(User, user_id) is None:
        return jsonify({"error": "用户不存在。"}), 404

    mark_private_messages_read(current_user.id, user_id)
    emit_unread_update(current_user.id)
    return jsonify(unread_payload(current_user.id))


# ---------------------------------------------------------------------------
# 错误处理
# ---------------------------------------------------------------------------
@app.errorhandler(413)
def request_too_large(error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "文件太大，单个文件不能超过 16 MB。"}), 413
    return "文件太大。", 413


@app.errorhandler(404)
def not_found(error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "接口不存在。"}), 404
    return "页面或文件不存在。", 404


# ---------------------------------------------------------------------------
# Socket.IO 事件
# ---------------------------------------------------------------------------
@socketio.on("connect")
def handle_connect(auth=None):
    # 未登录用户也可以连接，用来实时查看公屏；但不会加入任何用户房间。
    if not current_user.is_authenticated:
        return

    user_id = current_user.id
    join_room(user_room(user_id))
    mark_online(user_id, request.sid)


@socketio.on("disconnect")
def handle_disconnect(*args):
    mark_offline(request.sid)


@socketio.on("public_message")
def handle_public_message(data):
    if not current_user.is_authenticated:
        emit_chat_error("请先登录后再发送消息。")
        return

    if not isinstance(data, dict):
        emit_chat_error("消息格式不正确。")
        return

    content = normalize_text(data.get("content"))
    if not content:
        emit_chat_error("消息不能为空。")
        return
    if len(content) > MAX_MESSAGE_LENGTH:
        emit_chat_error(f"消息不能超过 {MAX_MESSAGE_LENGTH} 个字符。")
        return

    try:
        message = save_message(current_user.id, content)
    except Exception:
        db.session.rollback()
        app.logger.exception("保存公屏消息失败")
        emit_chat_error("消息发送失败，请稍后重试。")
        return

    socketio.emit("public_message", serialize_message(message))


@socketio.on("private_message")
def handle_private_message(data):
    if not current_user.is_authenticated:
        emit_chat_error("请先登录后再发送消息。")
        return

    if not isinstance(data, dict):
        emit_chat_error("消息格式不正确。")
        return

    receiver_id = parse_int(data.get("receiver_id"))
    if receiver_id is None or receiver_id == current_user.id:
        emit_chat_error("私聊对象不正确。")
        return

    receiver = db.session.get(User, receiver_id)
    if receiver is None:
        emit_chat_error("私聊对象不存在。")
        return

    content = normalize_text(data.get("content"))
    if not content:
        emit_chat_error("消息不能为空。")
        return
    if len(content) > MAX_MESSAGE_LENGTH:
        emit_chat_error(f"消息不能超过 {MAX_MESSAGE_LENGTH} 个字符。")
        return

    try:
        message = save_message(
            sender_id=current_user.id,
            content=content,
            receiver_id=receiver_id,
        )
    except Exception:
        db.session.rollback()
        app.logger.exception("保存私聊消息失败")
        emit_chat_error("消息发送失败，请稍后重试。")
        return

    base_payload = serialize_message(message)
    socketio.emit(
        "private_message",
        {**base_payload, "direction": "outgoing"},
        to=user_room(current_user.id),
    )
    socketio.emit(
        "private_message",
        {**base_payload, "direction": "incoming"},
        to=user_room(receiver_id),
    )
    emit_unread_update(receiver_id)


@socketio.on("file_message")
def handle_file_message(data):
    if not current_user.is_authenticated:
        emit_chat_error("请先登录后再发送文件。")
        return

    if not isinstance(data, dict):
        emit_chat_error("消息格式不正确。")
        return

    file_id = parse_int(data.get("file_id"))
    if file_id is None:
        emit_chat_error("文件参数不正确。")
        return

    shared_file = db.session.get(SharedFile, file_id)
    if shared_file is None or shared_file.uploader_id != current_user.id:
        emit_chat_error("文件不存在，或者不属于当前用户。")
        return
    if shared_file.message is not None:
        emit_chat_error("这个文件已经发送过了。")
        return

    raw_receiver_id = data.get("receiver_id")
    receiver_id = None
    if raw_receiver_id not in (None, ""):
        receiver_id = parse_int(raw_receiver_id)
        if receiver_id is None or receiver_id == current_user.id:
            emit_chat_error("私聊对象不正确。")
            return
        if db.session.get(User, receiver_id) is None:
            emit_chat_error("私聊对象不存在。")
            return

    description = normalize_text(data.get("description"))
    if description is None:
        description = ""
    if len(description) > MAX_MESSAGE_LENGTH:
        emit_chat_error(f"文件说明不能超过 {MAX_MESSAGE_LENGTH} 个字符。")
        return

    try:
        message = save_message(
            sender_id=current_user.id,
            content=description,
            receiver_id=receiver_id,
            file_id=shared_file.id,
        )
    except Exception:
        db.session.rollback()
        app.logger.exception("保存文件消息失败")
        emit_chat_error("文件发送失败，请稍后重试。")
        return

    payload = serialize_message(message)
    if receiver_id is None:
        socketio.emit("public_message", payload)
    else:
        socketio.emit(
            "private_message",
            {**payload, "direction": "outgoing"},
            to=user_room(current_user.id),
        )
        socketio.emit(
            "private_message",
            {**payload, "direction": "incoming"},
            to=user_room(receiver_id),
        )
        emit_unread_update(receiver_id)


@socketio.on_error_default
def handle_socket_error(error):
    app.logger.error("Socket.IO 处理出错: %s", error, exc_info=True)
    try:
        emit_chat_error("服务器处理消息时出错，请稍后重试。")
    except Exception:
        pass


if __name__ == "__main__":
    # 默认监听所有网卡，方便同一局域网内的手机/电脑访问。
    # 如果只想本机使用，可以设置环境变量 CHAT_HOST=127.0.0.1。
    host = os.environ.get("CHAT_HOST", "0.0.0.0")
    port = int(os.environ.get("CHAT_PORT", "5000"))
    # 本机访问时默认开启调试；如果监听局域网地址，则默认关闭，避免暴露调试器。
    default_debug = "1" if host in ("127.0.0.1", "localhost") else "0"
    debug = os.environ.get("CHAT_DEBUG", default_debug) == "1"

    socketio.run(
        app,
        host=host,
        port=port,
        debug=debug,
        use_reloader=False,  # 避免调试重载器把同一个进程启动两次
        allow_unsafe_werkzeug=True,
    )
