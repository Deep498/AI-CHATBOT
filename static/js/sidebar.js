function configureSidebar(toggleId, sidebarId, layoutSelector, mobileQuery) {
    const toggle = document.getElementById(toggleId);
    const sidebar = document.getElementById(sidebarId);
    const layout = toggle && toggle.closest(layoutSelector);
    if (!toggle || !sidebar || !layout) return;

    const media = window.matchMedia(mobileQuery);

    function setOpen(open) {
        const isMobile = media.matches;
        const expanded = isMobile && open;
        layout.classList.toggle("sidebar-open", expanded);
        toggle.setAttribute("aria-expanded", String(expanded));
        toggle.setAttribute(
            "aria-label",
            expanded ? "Close navigation" : toggle.dataset.openLabel
        );
        sidebar.setAttribute("aria-hidden", String(isMobile && !expanded));
    }

    toggle.dataset.openLabel = toggle.getAttribute("aria-label");
    setOpen(false);

    toggle.addEventListener("click", () => {
        setOpen(toggle.getAttribute("aria-expanded") !== "true");
        if (toggle.getAttribute("aria-expanded") === "true") {
            const firstControl = sidebar.querySelector("a, button, input");
            if (firstControl) firstControl.focus();
        }
    });

    layout.addEventListener("click", (event) => {
        if (event.target === layout && layout.classList.contains("sidebar-open")) {
            setOpen(false);
            toggle.focus();
        } else if (
            media.matches &&
            (event.target.closest("a") || event.target.closest(".history-item")) &&
            sidebar.contains(event.target)
        ) {
            setOpen(false);
        }
    });

    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && layout.classList.contains("sidebar-open")) {
            setOpen(false);
            toggle.focus();
        }
    });

    const updateLayout = () => setOpen(false);
    if (media.addEventListener) {
        media.addEventListener("change", updateLayout);
    } else {
        media.addListener(updateLayout);
    }
}

configureSidebar(
    "user-sidebar-toggle",
    "user-sidebar",
    ".dashboard",
    "(max-width: 600px)"
);
configureSidebar(
    "admin-sidebar-toggle",
    "admin-sidebar",
    ".admin-layout",
    "(max-width: 768px)"
);
