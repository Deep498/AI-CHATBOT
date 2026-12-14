document.addEventListener("click", async (event) => {
    const imageLink = event.target.closest(".attachment-image-link");
    const previewButton = event.target.closest(".attachment-preview-button");
    const pdfPreviewButton = event.target.closest(".attachment-pdf-preview-button");
    const dialog = document.getElementById("attachment-preview-dialog");

    if (!dialog || typeof dialog.showModal !== "function") return;

    if (imageLink) {
        event.preventDefault();
        const image = dialog.querySelector(".attachment-preview-image");
        const text = dialog.querySelector(".attachment-preview-text");
        const title = dialog.querySelector(".attachment-preview-title");
        image.src = imageLink.dataset.imageUrl;
        image.alt = imageLink.dataset.imageName || "Image preview";
        image.hidden = false;
        dialog.querySelector(".attachment-preview-pdf").hidden = true;
        text.hidden = true;
        title.textContent = image.alt;
        dialog.showModal();
        return;
    }

    if (!previewButton && !pdfPreviewButton) return;
    const text = dialog.querySelector(".attachment-preview-text");
    const image = dialog.querySelector(".attachment-preview-image");
    const pdf = dialog.querySelector(".attachment-preview-pdf");
    const title = dialog.querySelector(".attachment-preview-title");
    const button = previewButton || pdfPreviewButton;
    const previewUrl = button.dataset.previewUrl;
    button.disabled = true;
    try {
        if (pdfPreviewButton) {
            image.hidden = true;
            image.removeAttribute("src");
            text.hidden = true;
            pdf.src = previewUrl;
            pdf.title = `Preview of ${button.dataset.previewName || "PDF"}`;
            pdf.hidden = false;
            title.textContent = button.dataset.previewName || "PDF preview";
            dialog.showModal();
            return;
        }
        const response = await fetch(previewUrl, {
            headers: { "X-Requested-With": "XMLHttpRequest" }
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "Could not load preview.");
        image.hidden = true;
        image.removeAttribute("src");
        pdf.hidden = true;
        pdf.removeAttribute("src");
        text.hidden = false;
        text.textContent = result.text;
        title.textContent = previewButton.dataset.previewName || "Document preview";
        dialog.showModal();
    } catch (error) {
        window.alert(error.message);
    } finally {
        button.disabled = false;
    }
});

document.addEventListener("click", (event) => {
    if (event.target.matches("[data-close-attachment-preview]")) {
        document.getElementById("attachment-preview-dialog")?.close();
    }
});

const attachmentDialog = document.getElementById("attachment-preview-dialog");
attachmentDialog?.addEventListener("close", () => {
    const image = attachmentDialog.querySelector(".attachment-preview-image");
    image.removeAttribute("src");
    attachmentDialog.querySelector(".attachment-preview-pdf").removeAttribute("src");
});
