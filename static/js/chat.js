(function () {
    "use strict";

    const MAX_MESSAGE_LENGTH = 2000;
    const HTML_ESCAPES = {
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;",
    };

    if (typeof io !== "function") {
        console.error("Socket.IO 客户端没有加载成功，实时消息将不可用。");
        return;
    }

    const socket = io({ withCredentials: true });

    const publicMessages = document.getElementById("publicMessages");
    const publicForm = document.getElementById("publicMessageForm");
    const publicInput = document.getElementById("publicMessageInput");
    const publicFileButton = document.getElementById("publicFileButton");
    const publicFileInput = document.getElementById("publicFileInput");
    const userList = document.getElementById("userList");
    const refreshUsersButton = document.getElementById("refreshUsersButton");
    const unreadTotalBadge = document.getElementById("unreadTotalBadge");
    const baseTitle = document.title;

    const privateModalElement = document.getElementById("privateChatModal");
    const privateModal = (
        privateModalElement && typeof bootstrap !== "undefined"
            ? new bootstrap.Modal(privateModalElement)
            : null
    );
    const privateMessages = document.getElementById("privateMessages");
    const privatePeerName = document.getElementById("privatePeerName");
    const privateForm = document.getElementById("privateMessageForm");
    const privateInput = document.getElementById("privateMessageInput");
    const privateFileButton = document.getElementById("privateFileButton");
    const privateFileInput = document.getElementById("privateFileInput");

    let currentPrivatePeer = null;
    let privateRenderedIds = new Set();
    let privateHistoryLoaded = false;
    let pendingPrivateMessages = [];
    let privateRequestSequence = 0;
    let refreshingUsers = false;
    let unreadCounts = normalizeUnreadCounts(window.UNREAD_COUNTS);

    function normalizeUnreadCounts(counts) {
        const result = {};
        Object.keys(counts || {}).forEach(function (key) {
            const count = Number(counts[key]) || 0;
            if (/^\d+$/.test(key) && count > 0) {
                result[key] = count;
            }
        });
        return result;
    }

    function setUnreadBadge(element, count) {
        element.textContent = count > 99 ? "99+" : String(count);
        element.classList.toggle("d-none", count === 0);
    }

    function updateUnreadTotal() {
        const total = Object.keys(unreadCounts).reduce(function (sum, key) {
            return sum + unreadCounts[key];
        }, 0);

        if (unreadTotalBadge) {
            unreadTotalBadge.textContent = total + " 条未读";
            unreadTotalBadge.classList.toggle("d-none", total === 0);
        }
        document.title = total > 0 ? "(" + total + ") " + baseTitle : baseTitle;
    }

    function applyUnreadCounts(counts) {
        unreadCounts = normalizeUnreadCounts(counts);
        document.querySelectorAll("[data-unread-badge]").forEach(function (badge) {
            setUnreadBadge(badge, unreadCounts[badge.dataset.unreadBadge] || 0);
        });
        updateUnreadTotal();
    }

    function fetchUnreadCounts() {
        if (window.CURRENT_USER_ID === null) {
            return;
        }
        fetch("/api/unread", { cache: "no-store", headers: { Accept: "application/json" } })
            .then(function (response) {
                return response.ok ? response.json() : null;
            })
            .then(function (body) {
                if (body) {
                    applyUnreadCounts(body.counts);
                }
            })
            .catch(function (error) {
                console.error("获取未读数失败:", error);
            });
    }

    function markPeerRead(peerId) {
        if (!peerId) {
            return;
        }
        fetch("/api/private_messages/" + encodeURIComponent(peerId) + "/read", {
            method: "POST",
            headers: { Accept: "application/json" },
        })
            .then(function (response) {
                return response.ok ? response.json() : null;
            })
            .then(function (body) {
                if (body) {
                    applyUnreadCounts(body.counts);
                }
            })
            .catch(function (error) {
                console.error("标记已读失败:", error);
            });
    }

    function escapeHtml(value) {
        return String(value ?? "").replace(/[&<>"']/g, function (character) {
            return HTML_ESCAPES[character];
        });
    }

    function buildFileHtml(file) {
        if (!file) {
            return "";
        }
        return (
            '<div class="file-box">' +
                '<span class="file-icon">📎</span>' +
                '<a href="' + escapeHtml(file.url) + '" download="' + escapeHtml(file.name) + '">' +
                    escapeHtml(file.name) +
                "</a>" +
                '<span class="file-size">' + escapeHtml(file.size_text || "") + "</span>" +
            "</div>"
        );
    }

    function buildMessageHtml(data) {
        const senderName = data.direction === "outgoing" ? "我" : data.sender_name;
        const contentHtml = data.content
            ? '<div class="message-content">' + escapeHtml(data.content) + "</div>"
            : "";

        return (
            '<div class="message-head">' +
                "<strong>" + escapeHtml(senderName) + "</strong>" +
                "<time>" + escapeHtml(data.timestamp) + "</time>" +
            "</div>" +
            buildFileHtml(data.file) +
            contentHtml
        );
    }

    function makeMessageElement(data, isPrivate) {
        const item = document.createElement("div");
        item.className = "message-item";
        item.dataset.messageId = data.id;

        if (isPrivate && data.direction === "outgoing") {
            item.classList.add("message-outgoing");
        } else if (isPrivate && data.direction === "incoming") {
            item.classList.add("message-incoming");
        }

        item.innerHTML = buildMessageHtml(data);
        return item;
    }

    function removeEmptyHints(container) {
        if (!container) {
            return;
        }
        container.querySelectorAll(".empty-hint").forEach(function (hint) {
            hint.remove();
        });
    }

    function scrollToBottom(container) {
        if (container) {
            container.scrollTop = container.scrollHeight;
        }
    }

    function addPublicMessage(data) {
        if (!publicMessages || !data) {
            return;
        }

        const existing = publicMessages.querySelector(
            '[data-message-id="' + data.id + '"]'
        );
        if (existing) {
            return;
        }

        removeEmptyHints(publicMessages);
        publicMessages.appendChild(makeMessageElement(data, false));
        scrollToBottom(publicMessages);
    }

    function renderPrivateMessage(data) {
        if (!privateMessages || !data || !currentPrivatePeer) {
            return;
        }

        const key = String(data.id);
        if (privateRenderedIds.has(key)) {
            return;
        }
        privateRenderedIds.add(key);

        removeEmptyHints(privateMessages);
        privateMessages.appendChild(makeMessageElement(data, true));
        scrollToBottom(privateMessages);
    }

    function handleIncomingPrivateMessage(data) {
        if (!currentPrivatePeer || !data) {
            return;
        }

        const peerId = String(currentPrivatePeer.id);
        const belongsToOpenChat = (
            String(data.sender_id) === peerId ||
            String(data.receiver_id) === peerId
        );
        if (!belongsToOpenChat) {
            return;
        }

        if (!privateHistoryLoaded) {
            pendingPrivateMessages.push(data);
            return;
        }
        renderPrivateMessage(data);
        // 对话正开着且页面可见时，收到的消息立刻算已读。
        if (String(data.sender_id) === peerId && document.visibilityState === "visible") {
            markPeerRead(peerId);
        }
    }

    function setUserPresence(userId, isOnline) {
        const row = document.querySelector(
            '.user-row[data-user-id="' + userId + '"]'
        );
        if (!row) {
            return false;
        }

        const dot = row.querySelector(".status-dot");
        const label = row.querySelector(".status-text");
        if (dot) {
            dot.classList.toggle("online", isOnline);
            dot.classList.toggle("offline", !isOnline);
        }
        if (label) {
            label.textContent = isOnline ? "在线" : "离线";
            label.classList.toggle("text-success", isOnline);
            label.classList.toggle("text-muted", !isOnline);
        }
        return true;
    }

    function renderUserList(users) {
        if (!userList) {
            return;
        }

        userList.innerHTML = "";
        if (!users.length) {
            const empty = document.createElement("div");
            empty.className = "list-group-item text-muted";
            empty.textContent = "还没有其他注册用户。";
            userList.appendChild(empty);
            return;
        }

        users.forEach(function (user) {
            const row = document.createElement("div");
            row.className = "list-group-item user-row";
            row.dataset.userId = String(user.id);

            const dot = document.createElement("span");
            dot.className = "status-dot " + (user.online ? "online" : "offline");

            const name = document.createElement("span");
            name.className = "user-name";
            name.textContent = user.username;

            const status = document.createElement("span");
            status.className = "status-text " + (user.online ? "text-success" : "text-muted");
            status.textContent = user.online ? "在线" : "离线";

            const unread = document.createElement("span");
            unread.className = "badge rounded-pill bg-danger unread-badge";
            unread.dataset.unreadBadge = String(user.id);
            setUnreadBadge(unread, unreadCounts[String(user.id)] || 0);

            const button = document.createElement("button");
            button.type = "button";
            button.className = "btn btn-sm btn-outline-primary ms-auto private-chat-btn";
            button.dataset.userId = String(user.id);
            button.dataset.username = user.username;
            button.textContent = "私聊";

            row.append(dot, name, status, unread, button);
            userList.appendChild(row);
        });
    }

    async function refreshUsers() {
        if (
            !userList ||
            window.CURRENT_USER_ID === null ||
            refreshingUsers
        ) {
            return;
        }

        refreshingUsers = true;
        try {
            const response = await fetch("/api/users", {
                cache: "no-store",
                headers: { Accept: "application/json" },
            });
            if (!response.ok) {
                return;
            }
            renderUserList(await response.json());
        } catch (error) {
            console.error("刷新用户列表失败:", error);
        } finally {
            refreshingUsers = false;
        }
    }

    function openPrivateChat(userId, username) {
        if (!privateModal || !privateMessages || !privatePeerName) {
            return;
        }

        const peerId = String(userId);
        const requestSequence = ++privateRequestSequence;
        currentPrivatePeer = { id: peerId, username: username };
        privateRenderedIds = new Set();
        privateHistoryLoaded = false;
        pendingPrivateMessages = [];

        privatePeerName.textContent = username;
        privateMessages.innerHTML = '<div class="empty-hint">正在加载历史消息……</div>';
        if (privateInput) {
            privateInput.value = "";
        }
        privateModal.show();
        markPeerRead(peerId);

        fetch("/api/private_messages/" + encodeURIComponent(peerId), {
            cache: "no-store",
            headers: { Accept: "application/json" },
        })
            .then(function (response) {
                if (response.status === 401) {
                    window.location.href = "/login";
                    throw new Error("登录状态已失效，请重新登录。");
                }
                if (!response.ok) {
                    return response.json().catch(function () { return {}; }).then(function (body) {
                        throw new Error(body.error || "历史消息加载失败。");
                    });
                }
                return response.json();
            })
            .then(function (messages) {
                if (
                    requestSequence !== privateRequestSequence ||
                    !currentPrivatePeer ||
                    currentPrivatePeer.id !== peerId
                ) {
                    return;
                }

                privateMessages.innerHTML = "";
                privateRenderedIds = new Set();
                privateHistoryLoaded = true;

                messages.forEach(renderPrivateMessage);
                const pending = pendingPrivateMessages;
                pendingPrivateMessages = [];
                pending.forEach(renderPrivateMessage);
                // 加载期间到达的消息在标记已读之后才渲染，这里补一次。
                if (pending.length && document.visibilityState === "visible") {
                    markPeerRead(peerId);
                }

                if (!messages.length && !pending.length) {
                    privateMessages.innerHTML =
                        '<div class="empty-hint">还没有私聊消息，打个招呼吧。</div>';
                }
                scrollToBottom(privateMessages);
            })
            .catch(function (error) {
                if (
                    requestSequence !== privateRequestSequence ||
                    !currentPrivatePeer ||
                    currentPrivatePeer.id !== peerId
                ) {
                    return;
                }

                privateMessages.innerHTML = "";
                privateHistoryLoaded = true;
                const pending = pendingPrivateMessages;
                pendingPrivateMessages = [];
                pending.forEach(renderPrivateMessage);

                if (!privateMessages.querySelector(".message-item")) {
                    privateMessages.innerHTML =
                        '<div class="empty-hint">' +
                        escapeHtml(error.message || "历史消息加载失败。") +
                        "</div>";
                }
                console.error("加载私聊历史消息失败:", error);
            });
    }

    function sendPublicMessage() {
        if (!publicInput) {
            return;
        }
        const content = publicInput.value.trim();
        if (!content) {
            return;
        }
        if (content.length > MAX_MESSAGE_LENGTH) {
            alert("消息不能超过 " + MAX_MESSAGE_LENGTH + " 个字符。");
            return;
        }
        socket.emit("public_message", { content: content });
        publicInput.value = "";
        publicInput.focus();
    }

    function sendPrivateMessage() {
        if (!privateInput || !currentPrivatePeer) {
            return;
        }
        const content = privateInput.value.trim();
        if (!content) {
            return;
        }
        if (content.length > MAX_MESSAGE_LENGTH) {
            alert("消息不能超过 " + MAX_MESSAGE_LENGTH + " 个字符。");
            return;
        }
        socket.emit("private_message", {
            receiver_id: currentPrivatePeer.id,
            content: content,
        });
        privateInput.value = "";
        privateInput.focus();
    }

    function setUploadBusy(button, busy) {
        if (!button) {
            return;
        }
        if (!button.dataset.originalText) {
            button.dataset.originalText = button.textContent;
        }
        button.disabled = busy;
        button.textContent = busy ? "上传中……" : button.dataset.originalText;
    }

    async function uploadAndSendFile(file, receiverId, button) {
        const description = window.prompt("给文件加一句说明（可以留空）：", "");
        if (description === null) {
            return;
        }
        if (description.length > MAX_MESSAGE_LENGTH) {
            alert("文件说明不能超过 " + MAX_MESSAGE_LENGTH + " 个字符。");
            return;
        }

        const formData = new FormData();
        formData.append("file", file);
        setUploadBusy(button, true);

        try {
            const response = await fetch("/api/upload", {
                method: "POST",
                body: formData,
            });
            const body = await response.json().catch(function () { return {}; });

            if (response.status === 401) {
                window.location.href = "/login";
                return;
            }
            if (!response.ok) {
                throw new Error(body.error || "文件上传失败。");
            }

            const payload = {
                file_id: body.file.id,
                description: description.trim(),
            };
            if (receiverId !== null) {
                payload.receiver_id = receiverId;
            }
            socket.emit("file_message", payload);
        } catch (error) {
            alert(error.message || "文件上传失败。");
            console.error("上传文件失败:", error);
        } finally {
            setUploadBusy(button, false);
        }
    }

    function setupPublicChat() {
        if (publicForm && publicInput) {
            publicForm.addEventListener("submit", function (event) {
                event.preventDefault();
                sendPublicMessage();
            });
        }

        if (publicFileButton && publicFileInput) {
            publicFileButton.addEventListener("click", function () {
                publicFileInput.click();
            });
            publicFileInput.addEventListener("change", function () {
                const file = publicFileInput.files[0];
                publicFileInput.value = "";
                if (file) {
                    uploadAndSendFile(file, null, publicFileButton);
                }
            });
        }
    }

    function setupPrivateChat() {
        if (privateForm && privateInput) {
            privateForm.addEventListener("submit", function (event) {
                event.preventDefault();
                sendPrivateMessage();
            });
        }

        if (privateFileButton && privateFileInput) {
            privateFileButton.addEventListener("click", function () {
                if (currentPrivatePeer) {
                    privateFileInput.click();
                }
            });
            privateFileInput.addEventListener("change", function () {
                const file = privateFileInput.files[0];
                privateFileInput.value = "";
                if (file && currentPrivatePeer) {
                    uploadAndSendFile(file, currentPrivatePeer.id, privateFileButton);
                }
            });
        }

        if (userList) {
            // 使用事件委托，这样刷新用户列表后，新生成的“私聊”按钮仍然可用。
            userList.addEventListener("click", function (event) {
                const button = event.target.closest(".private-chat-btn");
                if (button) {
                    openPrivateChat(button.dataset.userId, button.dataset.username);
                }
            });
        }

        if (refreshUsersButton) {
            refreshUsersButton.addEventListener("click", async function () {
                refreshUsersButton.disabled = true;
                try {
                    await refreshUsers();
                } finally {
                    refreshUsersButton.disabled = false;
                }
            });
        }

        if (privateModalElement) {
            privateModalElement.addEventListener("shown.bs.modal", function () {
                if (privateInput) {
                    privateInput.focus();
                }
                scrollToBottom(privateMessages);
            });
            privateModalElement.addEventListener("hidden.bs.modal", function () {
                privateRequestSequence += 1;
                currentPrivatePeer = null;
                privateRenderedIds = new Set();
                privateHistoryLoaded = false;
                pendingPrivateMessages = [];
            });
        }
    }

    function setupKeepAlive() {
        if (window.CURRENT_USER_ID === null) {
            return;
        }
        // 定期访问一个需要登录的接口，让浏览器保持活跃；
        // 真正“关闭浏览器后仍然登录”靠的是 remember_token Cookie。
        window.setInterval(function () {
            fetch("/api/keepalive", { cache: "no-store" }).catch(function () {});
        }, 5 * 60 * 1000);
    }

    socket.on("public_message", addPublicMessage);
    socket.on("private_message", handleIncomingPrivateMessage);
    socket.on("presence", function (data) {
        // 如果这个用户还不在列表里（例如对方刚刚注册），重新拉取一次列表。
        if (!setUserPresence(data.user_id, Boolean(data.online))) {
            refreshUsers();
        }
    });
    socket.on("unread_update", function (data) {
        applyUnreadCounts(data && data.counts);
        // 未读来自一个还没出现在列表里的用户时，补拉一次列表。
        const missing = Object.keys(unreadCounts).some(function (userId) {
            return !userList || !userList.querySelector('.user-row[data-user-id="' + userId + '"]');
        });
        if (missing) {
            refreshUsers();
        }
    });
    socket.on("chat_error", function (data) {
        alert((data && data.message) || "操作失败，请稍后重试。");
    });
    socket.on("connect_error", function (error) {
        console.error("Socket.IO 连接失败:", error);
    });
    socket.on("disconnect", function (reason) {
        console.info("Socket.IO 已断开:", reason);
    });
    socket.on("connect", function () {
        refreshUsers();
        fetchUnreadCounts();
    });

    document.addEventListener("visibilitychange", function () {
        if (
            document.visibilityState === "visible" &&
            currentPrivatePeer &&
            privateModalElement &&
            privateModalElement.classList.contains("show")
        ) {
            markPeerRead(currentPrivatePeer.id);
        }
    });

    document.addEventListener("DOMContentLoaded", function () {
        setupPublicChat();
        setupPrivateChat();
        setupKeepAlive();
        applyUnreadCounts(unreadCounts);
        scrollToBottom(publicMessages);
    });
})();
