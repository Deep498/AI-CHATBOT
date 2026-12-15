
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
let selectedFiles = [];
const selectedFilePreviewUrls = new WeakMap();
let recognition = null;
let isListening = false;
let currentAbortController = null;
const MAX_FILES_PER_MESSAGE = 5;
const PREVIEWABLE_TEXT_EXTENSIONS = new Set([
    "txt", "csv", "py", "js", "jsx", "ts", "tsx", "java", "c", "h",
    "cpp", "hpp", "cs", "go", "rs", "php", "rb", "swift", "kt", "dart",
    "sql", "sh", "bash", "html", "css", "scss", "json", "jsonl", "yaml",
    "yml", "toml", "xml", "md", "markdown", "r", "ps1", "bat", "vue",
    "svelte", "ipynb", "ini", "cfg", "conf", "log"
]);

function getSelectedFilePreviewUrl(file) {
    if (selectedFilePreviewUrls.has(file)) {
        return selectedFilePreviewUrls.get(file);
    }

    const extension = file.name.split(".").pop().toLowerCase();
    const previewFile = PREVIEWABLE_TEXT_EXTENSIONS.has(extension)
        ? new Blob([file], { type: "text/plain;charset=utf-8" })
        : file;
    const url = URL.createObjectURL(previewFile);
    selectedFilePreviewUrls.set(file, url);
    return url;
}

function releaseSelectedFilePreview(file) {
    const url = selectedFilePreviewUrls.get(file);
    if (url) {
        URL.revokeObjectURL(url);
        selectedFilePreviewUrls.delete(file);
    }
}

function renderAttachmentPreview() {
    if (!attachmentPreview) return;
    attachmentPreview.replaceChildren();
    if (!selectedFiles.length) {
        attachmentPreview.hidden = true;
        return;
    }
    selectedFiles.forEach((file, index) => {
        const card = document.createElement("div");
        card.className = "attachment-preview-card";

        const previewLink = document.createElement("a");
        previewLink.className = "attachment-preview-link";
        previewLink.href = getSelectedFilePreviewUrl(file);
        previewLink.target = "_blank";
        previewLink.rel = "noopener noreferrer";
        previewLink.title = `Open preview of ${file.name || "file"}`;

        const extension = file.name.includes(".")
            ? file.name.split(".").pop().toUpperCase()
            : "";
        const isImage = file.type.startsWith("image/") ||
            /\.(png|jpe?g|gif|webp)$/i.test(file.name);
        if (isImage) {
            const thumbnail = document.createElement("img");
            thumbnail.className = "attachment-preview-thumbnail";
            thumbnail.src = getSelectedFilePreviewUrl(file);
            thumbnail.alt = file.name || "Image preview";
            previewLink.appendChild(thumbnail);
        } else {
            const fileIcon = document.createElement("span");
            fileIcon.className = `attachment-preview-file-icon${extension === "PDF" ? " pdf" : ""}`;
            fileIcon.setAttribute("aria-hidden", "true");
            fileIcon.textContent = extension.slice(0, 5) || "FILE";
            previewLink.appendChild(fileIcon);
        }

        const filename = document.createElement("span");
        filename.className = "attachment-preview-filename";
        filename.textContent = file.name || "pasted-file";
        previewLink.appendChild(filename);

        const removeBtn = document.createElement("button");
        removeBtn.type = "button";
        removeBtn.className = "attachment-preview-remove";
        removeBtn.setAttribute("aria-label", `Remove ${file.name || "file"}`);
        removeBtn.textContent = "×";
        removeBtn.addEventListener("click", () => {
            selectedFiles.splice(index, 1);
            releaseSelectedFilePreview(file);
            if (fileInput && !selectedFiles.length) fileInput.value = "";
            renderAttachmentPreview();
        });

        card.append(previewLink, removeBtn);
        attachmentPreview.appendChild(card);
    });
    attachmentPreview.hidden = false;
}

function addSelectedFiles(fileList) {
    if (!fileList || !fileList.length) return;
    for (const file of fileList) {
        if (selectedFiles.length >= MAX_FILES_PER_MESSAGE) {
            alert(`You can attach up to ${MAX_FILES_PER_MESSAGE} files per message.`);
            break;
        }
        selectedFiles.push(file);
    }
    renderAttachmentPreview();
}

function speakText(text) {
    if (!("speechSynthesis" in window) || !text) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.rate = 1.0;
    utterance.pitch = 1.0;
    window.speechSynthesis.speak(utterance);
}

function escapeMarkdownHtml(text) {
    return text.replace(/[&<>"']/g, character => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[character]);
}

function renderMarkdownInline(text) {
    return escapeMarkdownHtml(text)
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
        .replace(/(^|[^*])\*([^*]+)\*/g, "$1<em>$2</em>")
        .replace(/~~(.+?)~~/g, "<del>$1</del>")
        .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (match, label, url) => {
            return `<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`;
        });
}

function renderMarkdown(text) {
    const lines = String(text || "").replace(/\r\n?/g, "\n").split("\n");
    const blocks = [];
    let paragraph = [];
    let listItems = [];
    let listType = "";
    let codeLines = null;

    const flushParagraph = () => {
        if (paragraph.length) {
            blocks.push(`<p>${paragraph.map(renderMarkdownInline).join("<br>")}</p>`);
            paragraph = [];
        }
    };
    const flushList = () => {
        if (listItems.length) {
            blocks.push(`<${listType}>${listItems.map(item => `<li>${renderMarkdownInline(item)}</li>`).join("")}</${listType}>`);
            listItems = [];
            listType = "";
        }
    };
    const tableCells = line => line.trim().replace(/^\||\|$/g, "").split("|").map(cell => cell.trim());
    const isTableRule = line => tableCells(line).every(cell => /^:?-{3,}:?$/.test(cell));

    for (let index = 0; index < lines.length; index += 1) {
        const line = lines[index];
        if (line.trim().startsWith("```")) {
            flushParagraph();
            flushList();
            if (codeLines) {
                blocks.push(`<pre><code>${escapeMarkdownHtml(codeLines.join("\n"))}</code></pre>`);
                codeLines = null;
            } else {
                codeLines = [];
            }
            continue;
        }
        if (codeLines) {
            codeLines.push(line);
            continue;
        }

        const nextLine = lines[index + 1] || "";
        if (line.includes("|") && nextLine.includes("|") && isTableRule(nextLine)) {
            flushParagraph();
            flushList();
            const headers = tableCells(line);
            const rows = [];
            index += 2;
            while (index < lines.length && lines[index].includes("|") && lines[index].trim()) {
                rows.push(tableCells(lines[index]));
                index += 1;
            }
            index -= 1;
            blocks.push(
                `<div class="markdown-table-wrap"><table><thead><tr>${headers.map(cell => `<th>${renderMarkdownInline(cell)}</th>`).join("")}</tr></thead><tbody>${rows.map(row => `<tr>${headers.map((_, cellIndex) => `<td>${renderMarkdownInline(row[cellIndex] || "")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`
            );
            continue;
        }
        if (!line.trim()) {
            flushParagraph();
            flushList();
            continue;
        }

        const heading = line.match(/^(#{1,6})\s+(.+)$/);
        const list = line.match(/^\s*(?:[-*+]|\d+\.)\s+(.+)$/);
        const quote = line.match(/^\s*>\s?(.*)$/);
        if (heading) {
            flushParagraph();
            flushList();
            const level = heading[1].length;
            blocks.push(`<h${level}>${renderMarkdownInline(heading[2])}</h${level}>`);
        } else if (list) {
            flushParagraph();
            const type = /^\s*\d+\./.test(line) ? "ol" : "ul";
            if (listType && listType !== type) flushList();
            listType = type;
            listItems.push(list[1]);
        } else if (quote) {
            flushParagraph();
            flushList();
            blocks.push(`<blockquote>${renderMarkdownInline(quote[1])}</blockquote>`);
        } else if (/^\s*([-*_])\s*\1\s*\1+\s*$/.test(line)) {
            flushParagraph();
            flushList();
            blocks.push("<hr>");
        } else {
            paragraph.push(line);
        }
    }

    if (codeLines) {
        blocks.push(`<pre><code>${escapeMarkdownHtml(codeLines.join("\n"))}</code></pre>`);
    }
    flushParagraph();
    flushList();
    return blocks.join("");
}

async function uploadFilesToSupabase(files, csrfToken, signal) {
    const response = await fetch(chatForm.dataset.uploadUrl, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken
        },
        body: JSON.stringify({
            files: files.map(file => ({
                name: file.name,
                size: file.size
            }))
        }),
        signal
    });
    const data = await response.json();
    if (!response.ok) {
        throw new Error(data.error || "Unable to prepare file uploads.");
    }

    await Promise.all(data.uploads.map(async (upload, index) => {
        const result = await fetch(upload.signed_url, {
            method: "PUT",
            headers: {
                "Content-Type": files[index].type || "application/octet-stream"
            },
            body: files[index],
            signal
        });
        if (!result.ok) {
            throw new Error(`Could not upload ${files[index].name}. Please try again.`);
        }
    }));

    return data.uploads.map((upload, index) => ({
        path: upload.path,
        name: files[index].name
    }));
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
        if (fileInput.files && fileInput.files.length) {
            addSelectedFiles(fileInput.files);
            fileInput.value = "";
        }
    });
}

if (messageInput) {
    messageInput.addEventListener("input", () => {
        if (!messageInput.value.trim()) {
            usedVoiceInput = false;
        }
    });

    messageInput.addEventListener("paste", (event) => {
        const clipboardData = event.clipboardData || window.clipboardData;
        if (!clipboardData) return;

        const pastedFiles = [];
        if (clipboardData.files && clipboardData.files.length > 0) {
            for (const f of clipboardData.files) {
                pastedFiles.push(f);
            }
        } else if (clipboardData.items) {
            for (const item of clipboardData.items) {
                if (item.kind === "file") {
                    const f = item.getAsFile();
                    if (f) pastedFiles.push(f);
                }
            }
        }

        if (pastedFiles.length) {
            event.preventDefault();
            addSelectedFiles(pastedFiles);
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
        recognition.lang = "";
        recognition.continuous = true;
        recognition.interimResults = true;
        recognition.maxAlternatives = 1;

        let baseInputText = "";
        let finalTranscript = "";

        recognition.onstart = () => {
            isListening = true;
            baseInputText = messageInput.value.trim();
            finalTranscript = "";
            micButton.classList.add("listening");
            micButton.title = "Listening... Click to stop";
        };

        recognition.onresult = (event) => {
            let interim = "";
            for (let i = event.resultIndex; i < event.results.length; i++) {
                const piece = event.results[i][0].transcript;
                if (event.results[i].isFinal) {
                    finalTranscript += piece + " ";
                } else {
                    interim += piece;
                }
            }
            const spoken = (finalTranscript + interim).trim();
            if (spoken) {
                messageInput.value = baseInputText
                    ? `${baseInputText} ${spoken}`
                    : spoken;
                usedVoiceInput = true;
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
            if (messageInput.value.trim()) {
                messageInput.focus();
            }
        };

        micButton.addEventListener("click", () => {
            if (isLoading) return;
            if (isListening) {
                recognition.stop();
            } else {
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

function createAttachmentNameLink(name, url, className = "") {
    const link = document.createElement("a");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.className = className;
    link.textContent = name;
    return link;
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
        const fileName = createAttachmentNameLink(name, attachment.url);
        fileInfo.append(fileName, size);
        wrapper.appendChild(fileInfo);
    } else if (attachment.type === "audio") {
        const fileName = createAttachmentNameLink(
            name,
            attachment.url,
            "attachment-file-name"
        );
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
        const fileName = createAttachmentNameLink(name, attachment.url);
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
    if (role === "assistant") {
        content.innerHTML = renderMarkdown(message);
    } else {
        content.textContent = message;
    }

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

            const msgAttachments = Array.isArray(message.attachments) && message.attachments.length
                ? message.attachments
                : (message.attachment_name ? [{
                    attachment_url: message.attachment_url,
                    attachment_name: message.attachment_name,
                    attachment_type: message.attachment_type,
                    attachment_size: message.attachment_size,
                    attachment_preview_url: message.attachment_preview_url,
                    attachment_available: message.attachment_available,
                }] : []);

            const contentEl = addMessage(message.role, message.content, {
                createdAt: message.created_at,
                attachment: msgAttachments.length === 1 ? {
                    url: msgAttachments[0].attachment_url,
                    name: msgAttachments[0].attachment_name,
                    type: msgAttachments[0].attachment_type,
                    size: msgAttachments[0].attachment_size,
                    previewUrl: msgAttachments[0].attachment_preview_url,
                    available: msgAttachments[0].attachment_available
                } : null
            });

            if (msgAttachments.length > 1) {
                msgAttachments.forEach(att => {
                    addAttachment(contentEl.parentElement, {
                        url: att.attachment_url,
                        name: att.attachment_name,
                        type: att.attachment_type,
                        size: att.attachment_size,
                        previewUrl: att.attachment_preview_url,
                        available: att.attachment_available,
                    });
                });
            }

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
    const filesToSend = selectedFiles.slice();
    const isVoiceRequest = usedVoiceInput;
    usedVoiceInput = false;

    if ((!message && !filesToSend.length) || isLoading) return;

    setLoading(true);

    welcome.style.display = "none";

    const userContent = addMessage("user", message);
    filesToSend.forEach(fileToSend => {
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
    });

    messageInput.value = "";
    selectedFiles = [];
    if (fileInput) fileInput.value = "";
    renderAttachmentPreview();
    filesToSend.forEach(releaseSelectedFilePreview);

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
        if (filesToSend.length && chatForm.dataset.vercelUploads === "true") {
            const uploadedFiles = await uploadFilesToSupabase(
                filesToSend,
                csrfToken,
                currentAbortController.signal
            );
            fetchOptions = {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrfToken
                },
                body: JSON.stringify({
                    message: message,
                    conversation_id: currentConversationId,
                    is_voice: isVoiceRequest,
                    attachments: uploadedFiles
                }),
                signal: currentAbortController.signal
            };
        } else if (filesToSend.length) {
            const formData = new FormData();
            formData.append("message", message);
            if (currentConversationId) {
                formData.append("conversation_id", String(currentConversationId));
            }
            formData.append("is_voice", isVoiceRequest ? "true" : "false");
            filesToSend.forEach(f => formData.append("attachments", f));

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
                Array.from(
                    message || (filesToSend.length ? filesToSend[0].name : "New Chat")
                ).slice(0, 60).join("")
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

        aiContent.innerHTML = renderMarkdown(
            fullResponse || "The AI returned an empty response. Please try again."
        );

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
