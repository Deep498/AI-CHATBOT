
const chatForm = document.getElementById("chat-form");
const messageInput = document.getElementById("message-input");
const chatMessages = document.getElementById("chat-messages");
const sendButton = document.getElementById("send-button");
const welcome = document.getElementById("welcome");
const newChatButton = document.getElementById("new-chat");
const historyList = document.getElementById("history-list");
const attachButton = document.getElementById("attach-button");
const fileInput = document.getElementById("file-input");
const attachmentPreview = document.getElementById("attachment-preview");
const attachmentNameEl = document.getElementById("attachment-name");
const removeAttachmentBtn = document.getElementById("remove-attachment");
const micButton = document.getElementById("mic-button");
const stopButton = document.getElementById("stop-button");

let currentConversationId = null;
let isLoading = false;
let usedVoiceInput = false;
let selectedFile = null;
let recognition = null;
let isListening = false;
let currentAbortController = null;

function speakText(text) {
    if (!("speechSynthesis" in window) || !text) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.rate = 1.0;
    utterance.pitch = 1.0;
    window.speechSynthesis.speak(utterance);
}

function attachAudioButton(messageDiv, text) {
    if (!("speechSynthesis" in window) || !text) return;
    const audioBar = document.createElement("div");
    audioBar.className = "voice-audio-bar";

    const playBtn = document.createElement("button");
    playBtn.type = "button";
    playBtn.className = "voice-replay-btn";
    playBtn.textContent = "🔊 Play Audio";
    playBtn.onclick = () => speakText(text);

    const stopBtn = document.createElement("button");
    stopBtn.type = "button";
    stopBtn.className = "voice-stop-btn";
    stopBtn.textContent = "⏹ Stop";
    stopBtn.onclick = () => window.speechSynthesis.cancel();

    audioBar.appendChild(playBtn);
    audioBar.appendChild(stopBtn);
    messageDiv.appendChild(audioBar);
}

if (attachButton && fileInput) {
    attachButton.addEventListener("click", () => fileInput.click());

    fileInput.addEventListener("change", () => {
        const file = fileInput.files[0];
        if (!file) return;
        selectedFile = file;
        attachmentNameEl.textContent = `📎 ${file.name}`;
        attachmentPreview.hidden = false;
    });
}

if (removeAttachmentBtn) {
    removeAttachmentBtn.addEventListener("click", () => {
        selectedFile = null;
        if (fileInput) fileInput.value = "";
        attachmentPreview.hidden = true;
        attachmentNameEl.textContent = "";
    });
}

if (messageInput) {
    messageInput.addEventListener("paste", (event) => {
        const clipboardData = event.clipboardData || window.clipboardData;
        if (!clipboardData) return;

        let pastedFile = null;
        if (clipboardData.files && clipboardData.files.length > 0) {
            pastedFile = clipboardData.files[0];
        } else if (clipboardData.items) {
            for (const item of clipboardData.items) {
                if (item.kind === "file") {
                    pastedFile = item.getAsFile();
                    break;
                }
            }
        }

        if (pastedFile) {
            event.preventDefault();
            selectedFile = pastedFile;
            if (attachmentNameEl && attachmentPreview) {
                attachmentNameEl.textContent = `📎 ${pastedFile.name || "pasted-file"}`;
                attachmentPreview.hidden = false;
            }
        }
    });
}

if (stopButton) {
    stopButton.addEventListener("click", () => {
        if (currentAbortController) {
            currentAbortController.abort();
        }
        if ("speechSynthesis" in window) {
            window.speechSynthesis.cancel();
        }
    });
}

if (micButton) {
    const SpeechRecognition =
        window.SpeechRecognition || window.webkitSpeechRecognition;

    if (SpeechRecognition) {
        recognition = new SpeechRecognition();
        recognition.lang = "en-US";
        recognition.interimResults = false;
        recognition.maxAlternatives = 1;

        recognition.onstart = () => {
            isListening = true;
            micButton.classList.add("listening");
            micButton.title = "Listening... Click to stop";
        };

        recognition.onresult = (event) => {
            const transcript = event.results[0][0].transcript.trim();
            if (transcript) {
                messageInput.value = transcript;
                usedVoiceInput = true;
                chatForm.requestSubmit();
            }
        };

        recognition.onerror = () => {
            isListening = false;
            micButton.classList.remove("listening");
        };

        recognition.onend = () => {
            isListening = false;
            micButton.classList.remove("listening");
            micButton.title = "Ask with Microphone";
        };

        micButton.addEventListener("click", () => {
            if (isLoading) return;
            if (isListening) {
                recognition.stop();
            } else {
                usedVoiceInput = false;
                recognition.start();
            }
        });
    } else {
        micButton.title = "Voice input is not supported in this browser";
        micButton.disabled = true;
    }
}


// Enable or Disable Controls
function setLoading(value) {

    isLoading = value;

    sendButton.disabled = value;
    newChatButton.disabled = value;

    historyList.querySelectorAll(".history-item")
        .forEach(button => {
            button.disabled = value;
        });

}


// Display Message
function formatFileSize(bytes) {
    if (!Number.isFinite(bytes) || bytes < 0) return "";
    if (bytes < 1024) return `${bytes} B`;
    const units = ["KB", "MB", "GB"];
    let size = bytes / 1024;
    let unit = units[0];
    for (let index = 1; size >= 1024 && index < units.length; index += 1) {
        size /= 1024;
        unit = units[index];
    }
    return `${size.toFixed(size < 10 ? 1 : 0)} ${unit}`;
}

function addAttachment(container, attachment) {
    if (!attachment) return;
    const wrapper = document.createElement("div");
    wrapper.className = "message-attachment attachment-card";

    if (attachment.available === false) {
        wrapper.classList.add("attachment-unavailable");
        const label = document.createElement("strong");
        label.textContent = attachment.name || "Attachment";
        const notice = document.createElement("span");
        notice.textContent = "This attachment is no longer available.";
        wrapper.append(label, notice);
        container.appendChild(wrapper);
        return;
    }
    if (!attachment.url) return;

    const name = attachment.name || "Attached file";
    const size = document.createElement("span");
    size.className = "attachment-size";
    size.textContent = formatFileSize(attachment.size);

    if (attachment.type === "image") {
        const link = document.createElement("a");
        link.href = attachment.url;
        link.target = "_blank";
        link.rel = "noopener";
        link.className = "attachment-image-link";
        link.dataset.imageUrl = attachment.url;
        link.dataset.imageName = name;
        const image = document.createElement("img");
        image.src = attachment.objectUrl || attachment.url;
        image.alt = name;
        image.loading = "lazy";
        link.appendChild(image);
        wrapper.appendChild(link);
        const fileInfo = document.createElement("div");
        fileInfo.className = "attachment-file-info";
        const fileName = document.createElement("strong");
        fileName.textContent = name;
        fileInfo.append(fileName, size);
        wrapper.appendChild(fileInfo);
    } else if (attachment.type === "audio") {
        const fileName = document.createElement("strong");
        fileName.className = "attachment-file-name";
        fileName.textContent = name;
        wrapper.appendChild(fileName);
        const audio = document.createElement("audio");
        audio.controls = true;
        audio.preload = "none";
        audio.src = attachment.objectUrl || attachment.url;
        wrapper.appendChild(audio);
        const download = document.createElement("a");
        download.href = attachment.url;
        download.download = name;
        download.textContent = "Download";
        wrapper.append(size, download);
    } else {
        const fileIcon = document.createElement("span");
        fileIcon.className = "attachment-file-icon";
        fileIcon.setAttribute("aria-hidden", "true");
        fileIcon.textContent = attachment.type === "pdf" ? "PDF" : "FILE";
        const fileInfo = document.createElement("div");
        fileInfo.className = "attachment-file-info";
        const fileName = document.createElement("strong");
        fileName.textContent = name;
        fileInfo.append(fileName, size);
        const actions = document.createElement("div");
        actions.className = "attachment-actions";
        if (attachment.type === "pdf") {
            const open = document.createElement("a");
            open.href = attachment.url;
            open.target = "_blank";
            open.rel = "noopener";
            open.textContent = "Open PDF";
            actions.appendChild(open);
            const download = document.createElement("a");
            download.href = attachment.url;
            download.download = name;
            download.textContent = "Download";
            const preview = document.createElement("button");
            preview.type = "button";
            preview.className = "attachment-pdf-preview-button";
            preview.dataset.previewUrl = attachment.url;
            preview.dataset.previewName = name;
            preview.textContent = "Preview";
            actions.append(download, preview);
            wrapper.append(fileIcon, fileInfo, actions);
        } else {
            const open = document.createElement("a");
            open.href = attachment.url;
            open.target = "_blank";
            open.rel = "noopener";
            open.textContent = "Open";
            actions.appendChild(open);
            const download = document.createElement("a");
            download.href = attachment.url;
            download.download = name;
            download.textContent = "Download";
            actions.appendChild(download);
            if (attachment.previewUrl) {
                const previewButton = document.createElement("button");
                previewButton.type = "button";
                previewButton.className = "attachment-preview-button";
                previewButton.dataset.previewUrl = attachment.previewUrl;
                previewButton.dataset.previewName = name;
                previewButton.textContent = "Preview";
                actions.appendChild(previewButton);
            }
            wrapper.append(fileIcon, fileInfo, actions);
        }
    }

    container.appendChild(wrapper);
}

function addMessage(role, message, metadata = {}) {

    const messageDiv = document.createElement("div");

    messageDiv.className = `chat-message ${role}`;

    const name = document.createElement("strong");

    name.textContent =
        role === "user" ? "You" : "AI Assistant";

    const content = document.createElement("div");

    content.className = "message-content";
    content.textContent = message;

    messageDiv.appendChild(name);
    messageDiv.appendChild(content);
    addAttachment(messageDiv, metadata.attachment);
    if (metadata.createdAt) {
        const time = document.createElement("time");
        time.className = "chat-message-time";
        time.dateTime = metadata.createdAt;
        time.textContent = new Date(metadata.createdAt).toLocaleString();
        messageDiv.appendChild(time);
    }

    chatMessages.appendChild(messageDiv);

    chatMessages.scrollTop = chatMessages.scrollHeight;

    return content;
}


// Highlight Current Conversation
function highlightConversation() {

    document.querySelectorAll(".history-item")
        .forEach(item => {

            item.classList.toggle(
                "active",
                Number(item.dataset.id) === currentConversationId
            );

        });

}


// Add or Move Conversation in Sidebar
function updateHistory(id, title) {

    const emptyHistory =
        document.getElementById("empty-history");

    if (emptyHistory) {
        emptyHistory.remove();
    }

    let item = historyList.querySelector(
        `[data-id="${id}"]`
    );

    if (!item) {

        item = document.createElement("button");

        item.type = "button";
        item.className = "history-item";
        item.dataset.id = id;
        item.dataset.url = `/api/conversation/${id}/`;
        item.innerHTML = '<span class="history-title"></span><time class="history-date"></time>';

    }

    let titleElement = item.querySelector(".history-title");
    if (!titleElement) {
        item.replaceChildren();
        titleElement = document.createElement("span");
        titleElement.className = "history-title";
        item.appendChild(titleElement);
        const time = document.createElement("time");
        time.className = "history-date";
        item.appendChild(time);
    }
    titleElement.textContent = title;
    const historyTime = item.querySelector(".history-date");
    if (historyTime) {
        const now = new Date();
        historyTime.dateTime = now.toISOString();
        historyTime.textContent = now.toLocaleString();
    }

    item.disabled = isLoading;

    historyList.prepend(item);

    highlightConversation();
}


// Load Previous Chat
async function loadConversation(id, url) {

    if (isLoading) return;

    setLoading(true);

    try {

        const response = await fetch(url);

        if (!response.ok) {
            throw new Error("Unable to load conversation.");
        }

        if (response.status === 403) {
            throw new Error("Your security token expired. Refresh this page and try again.");
        }
        const data = await response.json();

        currentConversationId = Number(data.id);

        chatMessages.replaceChildren();

        welcome.style.display =
            data.messages.length ? "none" : "flex";

        data.messages.forEach(message => {

            addMessage(message.role, message.content, {
                createdAt: message.created_at,
                attachment: message.attachment_name ? {
                    url: message.attachment_url,
                    name: message.attachment_name,
                    type: message.attachment_type,
                    size: message.attachment_size,
                    previewUrl: message.attachment_preview_url,
                    available: message.attachment_available
                } : null
            });

        });

        highlightConversation();

    } catch (error) {

        alert(error.message);

    } finally {

        setLoading(false);

    }

}


// Sidebar Click
historyList.addEventListener("click", function (event) {

    const item = event.target.closest(".history-item");

    if (!item || isLoading) return;

    loadConversation(
        Number(item.dataset.id),
        item.dataset.url
    );

});


// Send Message
chatForm.addEventListener("submit", async function (event) {

    event.preventDefault();

    const message = messageInput.value.trim();
    const fileToSend = selectedFile;
    const isVoiceRequest = usedVoiceInput;
    usedVoiceInput = false;

    if ((!message && !fileToSend) || isLoading) return;

    setLoading(true);

    welcome.style.display = "none";

    const userContent = addMessage("user", message);
    if (fileToSend) {
        const objectUrl = URL.createObjectURL(fileToSend);
        addAttachment(userContent.parentElement, {
            url: objectUrl,
            objectUrl,
            name: fileToSend.name,
            size: fileToSend.size,
            available: true,
            type: fileToSend.type.startsWith("image/") ? "image" :
                fileToSend.type.startsWith("audio/") ? "audio" :
                    fileToSend.name.toLowerCase().endsWith(".pdf") ? "pdf" : "document"
        });
    }

    messageInput.value = "";
    selectedFile = null;
    if (fileInput) fileInput.value = "";
    if (attachmentPreview) attachmentPreview.hidden = true;

    const aiContent = addMessage(
        "assistant",
        "Thinking..."
    );

    let fullResponse = "";
    currentAbortController = new AbortController();
    if (stopButton) stopButton.hidden = false;
    sendButton.hidden = true;

    try {

        const csrfToken = chatForm.querySelector(
            "[name=csrfmiddlewaretoken]"
        ).value;

        let fetchOptions;
        if (fileToSend) {
            const formData = new FormData();
            formData.append("message", message);
            if (currentConversationId) {
                formData.append("conversation_id", String(currentConversationId));
            }
            formData.append("is_voice", isVoiceRequest ? "true" : "false");
            formData.append("attachment", fileToSend);

            fetchOptions = {
                method: "POST",
                headers: {
                    "X-CSRFToken": csrfToken
                },
                body: formData,
                signal: currentAbortController.signal
            };
        } else {
            fetchOptions = {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrfToken
                },
                body: JSON.stringify({
                    message: message,
                    conversation_id: currentConversationId,
                    is_voice: isVoiceRequest
                }),
                signal: currentAbortController.signal
            };
        }

        const response = await fetch(chatForm.action, fetchOptions);

        if (!response.ok) {

            if (response.status === 403) {
                throw new Error("Your security token expired. Refresh this page and try again.");
            }
            const data = await response.json();

            throw new Error(
                data.error || "Request failed."
            );

        }

        // Get Conversation ID
        const conversationId = response.headers.get(
            "X-Conversation-ID"
        );

        if (conversationId) {

            currentConversationId = Number(conversationId);

            updateHistory(
                currentConversationId,
                Array.from(message || (fileToSend && fileToSend.name) || "New Chat").slice(0, 60).join("")
            );

        }

        if (!response.body) {
            throw new Error("Streaming unavailable.");
        }

        const reader = response.body.getReader();

        const decoder = new TextDecoder("utf-8");

        while (true) {

            const { done, value } = await reader.read();

            if (done) break;

            const chunk = decoder.decode(
                value,
                { stream: true }
            );

            fullResponse += chunk;

            aiContent.textContent = fullResponse + " ▍";

            chatMessages.scrollTop =
                chatMessages.scrollHeight;

        }

        fullResponse += decoder.decode();

        aiContent.textContent =
            fullResponse || "No response received.";

        if (isVoiceRequest && fullResponse.trim()) {
            attachAudioButton(aiContent.parentElement, fullResponse);
            speakText(fullResponse);
        }

    } catch (error) {

        if (error.name === "AbortError") {
            const aiBubble = aiContent.parentElement;
            if (aiBubble) {
                aiBubble.remove();
            }
        } else {
            aiContent.textContent =
                (fullResponse ? fullResponse + "\n\n" : "") +
                "Error: " + error.message;
        }

    } finally {

        currentAbortController = null;
        if (stopButton) stopButton.hidden = true;
        sendButton.hidden = false;
        setLoading(false);

        messageInput.focus();

    }

});


// Enter Key
messageInput.addEventListener("keydown", function (event) {

    if (event.key === "Enter" && !event.shiftKey) {

        event.preventDefault();

        chatForm.requestSubmit();

    }

});


// New Chat
newChatButton.addEventListener("click", function () {

    if (isLoading) return;

    currentConversationId = null;

    chatMessages.replaceChildren();

    welcome.style.display = "flex";

    messageInput.value = "";

    highlightConversation();

    messageInput.focus();

});


// Chat Menu

const chatMenu = document.createElement("div");

chatMenu.className = "chat-context-menu";
chatMenu.hidden = true;

document.body.appendChild(chatMenu);


function closeChatMenu() {
    chatMenu.hidden = true;
}


// Add Three Dot Buttons
function addChatMenuButtons() {

    historyList.querySelectorAll(".history-item")
        .forEach(item => {

            if (item.parentElement.classList.contains("history-row")) {
                return;
            }

            const row = document.createElement("div");

            row.className = "history-row";

            item.before(row);

            row.appendChild(item);

            const menuButton = document.createElement("button");

            menuButton.type = "button";
            menuButton.className = "chat-menu-btn";
            menuButton.textContent = "⋯";

            menuButton.setAttribute(
                "aria-label",
                "Chat options"
            );

            row.appendChild(menuButton);

            menuButton.addEventListener("click", event => {

                event.stopPropagation();

                if (isLoading) return;

                showChatMenu(item, menuButton);

            });

        });

    // Remove empty rows
    historyList.querySelectorAll(".history-row")
        .forEach(row => {

            if (!row.querySelector(".history-item")) {
                row.remove();
            }

        });

}


// Show Menu
function showChatMenu(item, button) {

    chatMenu.replaceChildren();

    const pinButton = document.createElement("button");
    const isPinned = item.dataset.pinned === "true";
    pinButton.textContent = isPinned ? "📌 Unpin" : "📌 Pin";
    pinButton.onclick = () => {
        closeChatMenu();
        pinChat(item);
    };

    const renameButton = document.createElement("button");

    renameButton.textContent = "✎ Rename";

    renameButton.onclick = () => {

        closeChatMenu();

        renameChat(item);

    };


    const deleteButton = document.createElement("button");

    deleteButton.textContent = "Delete";

    deleteButton.className = "delete-option";

    deleteButton.onclick = () => {

        closeChatMenu();

        deleteChat(item);

    };

    chatMenu.appendChild(pinButton);
    chatMenu.appendChild(renameButton);
    chatMenu.appendChild(deleteButton);

    chatMenu.hidden = false;

    const rect = button.getBoundingClientRect();

    chatMenu.style.left = Math.max(
        8,
        Math.min(rect.left, window.innerWidth - chatMenu.offsetWidth - 8)
    ) + "px";

    chatMenu.style.top = Math.max(
        8,
        Math.min(rect.bottom + 5, window.innerHeight - chatMenu.offsetHeight - 8)
    ) + "px";

}


// Get CSRF Token
function getCSRFToken() {
    const cookie = document.cookie.split("; ").find(item => item.startsWith("csrftoken="));
    return cookie ? decodeURIComponent(cookie.slice("csrftoken=".length)) :
        chatForm.querySelector("[name=csrfmiddlewaretoken]").value;

}


// Rename Chat
async function renameChat(item) {

    if (isLoading) return;

    const id = item.dataset.id;

    const title = prompt(
        "Rename conversation:",
        (item.querySelector(".history-title") || item).textContent.trim()
    );

    if (title === null || !title.trim()) return;

    setLoading(true);

    try {

        const response = await fetch(
            `/api/conversation/${id}/rename/`,
            {
                method: "POST",

                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": getCSRFToken()
                },

                body: JSON.stringify({
                    title: title.trim()
                })
            }
        );

        if (response.status === 403) {
            throw new Error("Your security token expired. Refresh this page and try again.");
        }
        const data = await response.json();

        if (!response.ok) {

            throw new Error(
                data.error || "Rename failed."
            );

        }

        const titleElement = item.querySelector(".history-title");
        if (titleElement) titleElement.textContent = data.title;
        else item.textContent = data.title;

    } catch (error) {

        alert(error.message);

    } finally {

        setLoading(false);

    }

}


// Delete Chat
async function deleteChat(item) {

    if (isLoading) return;

    const id = Number(item.dataset.id);

    const confirmed = confirm(
        "Delete this conversation permanently?"
    );

    if (!confirmed) return;

    setLoading(true);

    try {

        const response = await fetch(
            `/api/conversation/${id}/delete/`,
            {
                method: "POST",

                headers: {
                    "X-CSRFToken": getCSRFToken()
                }
            }
        );

        if (response.status === 403) {
            throw new Error("Your security token expired. Refresh this page and try again.");
        }
        const data = await response.json();

        if (!response.ok) {

            throw new Error(
                data.error || "Delete failed."
            );

        }

        const row = item.closest(".history-row");

        if (row) {
            row.remove();
        } else {
            item.remove();
        }

        if (currentConversationId === id) {

            currentConversationId = null;

            chatMessages.replaceChildren();

            welcome.style.display = "flex";

            messageInput.value = "";

        }

        if (!historyList.querySelector(".history-item")) {

            const empty = document.createElement("p");

            empty.id = "empty-history";
            empty.textContent = "No saved chats yet";

            historyList.appendChild(empty);

        }

    } catch (error) {

        alert(error.message);

    } finally {

        setLoading(false);

    }

}


// Close Menu
document.addEventListener("click", event => {

    if (!chatMenu.contains(event.target)) {
        closeChatMenu();
    }

});

document.addEventListener("keydown", event => {

    if (event.key === "Escape") {
        closeChatMenu();
    }

});

window.addEventListener("resize", closeChatMenu);


// Automatically Add Menu to New Chats
const historyObserver = new MutationObserver(
    addChatMenuButtons
);

historyObserver.observe(historyList, {
    childList: true,
    subtree: true
});

addChatMenuButtons();


// Pin or Unpin Chat
async function pinChat(item) {
    const id = item.dataset.id;

    try {
        const response = await fetch(`/api/conversation/${id}/pin/`, {
            method: "POST",
            headers: {
                "X-CSRFToken": getCSRFToken()
            }
        });

        if (response.status === 403) {
            throw new Error("Your security token expired. Refresh this page and try again.");
        }
        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.error || "Pin failed.");
        }

        item.dataset.pinned = data.is_pinned ? "true" : "false";
        item.classList.toggle("pinned", data.is_pinned);

        const titleElement = item.querySelector(".history-title");
        const currentTitle = (titleElement || item).textContent.trim();
        const cleanTitle = currentTitle.replace(/^📌\s*/, "");
        if (titleElement) {
            titleElement.textContent = data.is_pinned ? `📌 ${cleanTitle}` : cleanTitle;
        }

        const row = item.closest(".history-row") || item;
        if (data.is_pinned) {
            historyList.prepend(row);
        }
    } catch (error) {
        alert(error.message);
    }
}
