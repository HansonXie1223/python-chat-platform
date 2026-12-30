# 简易聊天平台

一个使用 **Python + Flask + Flask-SocketIO** 搭建的小型聊天平台：账号保存在本机 SQLite 数据库里，支持公屏聊天、私聊（不需要加好友）、文件分享和“记住我”自动登录。未登录的访客也可以实时查看公屏，但不能发言或上传文件。

## 功能

- 注册、登录、退出登录；密码使用 Werkzeug 的哈希函数保存，不存明文。
- 公屏聊天：所有访问者可见，新消息通过 WebSocket 实时推送。
- 未登录访客：可以查看公屏和下载公屏文件，不能发送消息、上传文件或进入私聊。
- 私聊：在用户列表里点击“私聊”即可开始，不需要添加好友；双方都可以查看历史记录。
- 私聊未读提示：没看过的私聊会在用户列表里显示红色未读数，导航栏显示总未读数，浏览器标题也会带上 `(n)`。打开对应对话即自动清零；离线期间收到的消息同样计入，重启服务不会丢失。
- 文件分享：支持公屏文件和私聊文件，单个文件最大 16 MB。
- 私聊文件的下载权限：只有发送者和接收者可以下载；公屏文件所有人可下载。
- “记住我”：登录时勾选后，7 天内再次打开浏览器会自动恢复登录。
- 在线状态：显示用户在线/离线；新注册用户会自动出现在其他人的列表里。
- 界面资源全部放在本地 `static/vendor/`，运行时不需要访问 CDN。

## 运行环境

- Windows 10/11（其他系统也可以运行）
- Python 3.9 或更高版本（建议 3.11+）
- 本项目在 **Python 3.14.3 + Windows** 上实际测试通过
- 浏览器：Edge、Chrome 等现代浏览器

## 第一次运行

在 PowerShell 中进入项目目录，然后安装依赖：

```powershell
cd D:\Files\DeepSeekHarnessWorkspace\python-chat-platform
python -m pip install -r requirements.txt
```

如果访问 PyPI 较慢，可以使用清华镜像：

```powershell
python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

启动服务：

```powershell
python app.py
```

看到类似下面的输出后，在浏览器打开 <http://127.0.0.1:5000>：

```text
* Serving Flask app 'app'
* Running on all addresses (0.0.0.0)
* Running on http://127.0.0.1:5000
```

第一次访问时，点击“注册”创建账号即可。想测试私聊，可以再开一个**无痕窗口**或换一个浏览器注册第二个账号。

也可以双击 `run.bat` 启动。

## 局域网访问

服务默认监听 `0.0.0.0`，也就是允许同一个 Wi-Fi 下的手机或同学访问。在手机浏览器中打开 `http://电脑的局域网IP:5000` 即可，例如 `http://192.168.1.104:5000`。

如果只想让本机访问，不希望局域网里的其他设备连接，可以改回只监听本机：

```powershell
$env:CHAT_HOST = "127.0.0.1"
python app.py
```

第一次启动时 Windows 防火墙可能会询问是否允许 Python 通信，请选择允许。如果手机打不开，请检查 Windows 防火墙是否放行了 TCP 5000 端口，以及路由器是否开启了“AP 隔离/客户端隔离”。

> 这是学习用项目，默认使用 Flask 开发服务器，不要直接暴露到公网。

## “记住我”是怎么实现的

1. 登录页的“记住我”复选框会把 `remember=on` 提交给 `/login`。
2. `/login` 里调用 `login_user(user, remember=remember)`；Flask-Login 会写入一个带过期时间的 `remember_token` Cookie。
3. `config.py` 中的 `REMEMBER_COOKIE_DURATION = timedelta(days=7)` 控制有效期为 7 天。
4. 关闭浏览器后，会话 Cookie 会消失；下次访问时，Flask-Login 根据 `remember_token` 重新识别用户，并恢复登录。
5. 密钥保存在 `instance/secret_key` 中，所以重启服务不会让已记住的登录失效。**不要把这个文件发给别人，也不要删除它**，否则所有“记住我”的 Cookie 会失效。

没有勾选“记住我”的账号，只在当前浏览器会话中保持登录。

点击聊天界面右上角的“退出登录”时，除了结束当前会话，还会删除 `remember_token`，因此会回到匿名访客状态，可以继续登录另一个账号。

## 项目结构

```text
python-chat-platform/
├── app.py                  # Flask 路由、Socket.IO 事件、上传下载
├── config.py               # 配置：密钥、数据库、上传目录、Cookie
├── database.py             # 数据库增删查辅助函数
├── models.py               # User / Message / SharedFile 数据模型
├── requirements.txt        # Python 依赖
├── run.bat                 # Windows 启动脚本
├── instance/               # 运行时生成：chat.db、secret_key（不要提交）
├── uploads/                # 运行时生成：上传的文件
├── static/
│   ├── css/style.css
│   ├── js/chat.js          # 前端 Socket.IO 逻辑
│   └── vendor/             # 本地的 Bootstrap、Socket.IO 客户端
└── templates/
    ├── base.html
    ├── index.html
    ├── login.html
    └── register.html
```

## 数据保存位置

- 账号、消息、文件记录：`instance/chat.db`（SQLite）
- 上传的文件：`uploads/`
- 登录密钥：`instance/secret_key`

备份聊天数据时，把 `instance/` 和 `uploads/` 一起复制即可。

## 可调设置

可以通过环境变量调整，不需要改代码。PowerShell 示例：

```powershell
$env:CHAT_HOST = "0.0.0.0"     # 监听地址；0.0.0.0 表示允许局域网访问
$env:CHAT_PORT = "5000"         # 端口
$env:CHAT_DEBUG = "0"           # 1 开启调试，0 关闭
$env:CHAT_DATABASE_URI = "sqlite:///D:/my-chat/chat.db"
$env:CHAT_UPLOAD_FOLDER = "D:/my-chat/uploads"
$env:CHAT_COOKIE_SECURE = "0"   # 以后使用 HTTPS 时设为 1
python app.py
```

支持的常见文件扩展名在 `config.py` 的 `ALLOWED_EXTENSIONS` 中修改；文件大小上限在 `MAX_CONTENT_LENGTH` 中修改。

## 开发说明

- 即时通信使用 **Flask-SocketIO**。本项目使用 `async_mode="threading"`，没有使用 eventlet/gevent，因为它们在较新的 Python 版本上可能安装或运行不兼容；对本项目规模来说 threading 模式足够。
- 在线状态保存在服务进程内存里，服务重启后会清空，用户重新连接即可恢复。
- 公屏和私聊默认各加载最近 100 条历史消息，但数据库会保存全部消息。
- 公屏文件任何人（包括未登录访客）都可以下载；私聊文件只有发送者和接收者下载，其他已登录用户会收到 403。
- 未读状态保存在数据库 `messages.read_at` 列中（NULL 表示未读）。旧数据库首次启动时会自动补上该列，并把升级前的历史私聊视为已读。

## 常见问题

**端口 5000 被占用**

```powershell
$env:CHAT_PORT = "5001"
python app.py
```

**文件上传失败**

检查文件扩展名是否在 `config.py` 的 `ALLOWED_EXTENSIONS` 中，且大小不超过 16 MB。浏览器的提示会给出具体原因。

**“记住我”没有生效**

确认登录时勾选了复选框；确认浏览器没有禁用 Cookie；不要删除 `instance/secret_key`。另外，Cookie 是按地址隔离的：请始终用同一个地址登录，例如一直用 `http://127.0.0.1:5000`，或者一直用 `http://192.168.1.104:5000`；换了地址需要重新登录。

**想清空所有数据重新开始**

停止服务后删除 `instance/chat.db` 和 `uploads/` 里的文件，再重新启动。请先备份需要保留的内容。

## 安全说明与后续扩展

这是教学项目，已经做了密码哈希、会话保护、上传扩展名限制、随机存储文件名、私聊文件权限检查和 HTML 转义等基础防护。如果要把它放到公网，还应补充：

- HTTPS、反向代理和正式 WSGI 服务器
- 登录失败次数限制、验证码、密码重置
- CSRF 防护、内容安全策略（CSP）
- 消息撤回、群聊、数据库迁移等

在这些安全措施完成前，建议只在本地或可信的局域网中使用。
