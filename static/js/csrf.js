(function () {
    function cookieValue(name) {
        const prefix = name + "=";
        const item = document.cookie.split("; ").find(function (entry) {
            return entry.startsWith(prefix);
        });
        return item ? decodeURIComponent(item.slice(prefix.length)) : "";
    }

    document.addEventListener("submit", function (event) {
        const form = event.target;
        if (!(form instanceof HTMLFormElement) || form.method.toLowerCase() !== "post") {
            return;
        }
        if (form.id === "forgot-password-form") {
            const loginIdentifier = document.getElementById("id_username");
            const recoveryIdentifier = form.querySelector("#forgot-identifier");
            if (loginIdentifier && recoveryIdentifier) {
                recoveryIdentifier.value = loginIdentifier.value.trim();
            }
        }
        const token = cookieValue("csrftoken");
        const input = form.querySelector('input[name="csrfmiddlewaretoken"]');
        if (token && input) {
            input.value = token;
        }
    }, true);
})();
