/* GoatCare – shared JavaScript
   Handles: sidebar toggle, closing alert messages, show/hide password,
   delete confirmation. */

document.addEventListener("DOMContentLoaded", function () {

    // ---------- Sidebar toggle ----------
    const layout = document.getElementById("appLayout");
    const toggleButton = document.getElementById("sidebarToggle");
    const overlay = document.getElementById("sidebarOverlay");

    if (layout && toggleButton) {
        const isMobile = () => window.innerWidth <= 768;

        // Remember the collapsed/expanded choice on desktop
        if (localStorage.getItem("sidebarCollapsed") === "1") {
            layout.classList.add("collapsed");
        }

        toggleButton.addEventListener("click", function () {
            if (isMobile()) {
                layout.classList.toggle("sidebar-open");        // slide in/out
            } else {
                layout.classList.toggle("collapsed");           // shrink to icons
                localStorage.setItem("sidebarCollapsed",
                    layout.classList.contains("collapsed") ? "1" : "0");
            }
        });

        // Clicking the dark overlay closes the mobile sidebar
        if (overlay) {
            overlay.addEventListener("click", function () {
                layout.classList.remove("sidebar-open");
            });
        }
    }

    // ---------- Close flash messages ----------
    document.querySelectorAll(".alert-close").forEach(function (button) {
        button.addEventListener("click", function () {
            button.closest(".alert").remove();
        });
    });

    // ---------- Show / hide password ----------
    document.querySelectorAll(".toggle-password").forEach(function (button) {
        button.addEventListener("click", function () {
            const input = document.getElementById(button.dataset.target);
            const icon = button.querySelector("i");
            if (input.type === "password") {
                input.type = "text";
                icon.className = "fa-solid fa-eye-slash";
            } else {
                input.type = "password";
                icon.className = "fa-solid fa-eye";
            }
        });
    });

    // ---------- Confirmation before delete ----------
    // Any form with a data-confirm="..." attribute asks first.
    document.querySelectorAll("form[data-confirm]").forEach(function (form) {
        form.addEventListener("submit", function (event) {
            if (!confirm(form.dataset.confirm)) {
                event.preventDefault();   // user clicked Cancel
            }
        });
    });
});
