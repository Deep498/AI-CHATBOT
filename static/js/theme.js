(function () {
    const storageKey = "ai-chatbot-theme";
    let activeTheme = "dark";

    try {
        const savedTheme = window.localStorage.getItem(storageKey);
        if (savedTheme === "light" || savedTheme === "dark") {
            activeTheme = savedTheme;
        }
    } catch (error) {
        console.warn("Could not read the saved theme preference.", error);
    }

    document.documentElement.dataset.theme = activeTheme;

    function connectThemeToggles() {
        document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
            const label = button.querySelector("[data-theme-label]");

            function updateButton() {
                const nextTheme = activeTheme === "dark" ? "light" : "dark";
                const actionLabel = "Switch to " + nextTheme + " mode";
                button.setAttribute("aria-label", actionLabel);
                button.setAttribute("title", actionLabel);
                if (label) {
                    label.textContent = nextTheme.charAt(0).toUpperCase() + nextTheme.slice(1) + " mode";
                }
            }

            updateButton();
            button.addEventListener("click", function () {
                activeTheme = activeTheme === "dark" ? "light" : "dark";
                document.documentElement.dataset.theme = activeTheme;
                updateButton();
                try {
                    window.localStorage.setItem(storageKey, activeTheme);
                } catch (error) {
                    console.warn("Could not save the theme preference.", error);
                }
            });
        });

        document.querySelectorAll(".auth-form input[type='password']").forEach(function (input) {
            if (input.closest(".password-field")) {
                return;
            }

            const wrapper = document.createElement("div");
            wrapper.className = "password-field";
            input.parentNode.insertBefore(wrapper, input);
            wrapper.appendChild(input);

            const toggle = document.createElement("button");
            toggle.type = "button";
            toggle.className = "password-toggle-btn";
            toggle.setAttribute("aria-label", "Show password");
            toggle.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>';

            toggle.addEventListener("click", function () {
                const isHidden = input.type === "password";
                input.type = isHidden ? "text" : "password";
                toggle.setAttribute("aria-label", isHidden ? "Hide password" : "Show password");
            });

            wrapper.appendChild(toggle);
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", connectThemeToggles);
    } else {
        connectThemeToggles();
    }
})();
