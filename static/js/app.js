/**
 * CHESSMASTER Core UI Utilities: Theme toggle, CSRF helper, Toast notifications,
 * Confirmation modals, Scroll preservation, and Button request locking.
 */
(function () {
    "use strict";

    // Theme management
    const THEME_KEY = "chessmaster_theme";

    function applyTheme(theme) {
        document.documentElement.setAttribute("data-theme", theme);
        const icon = document.getElementById("themeToggleIcon");
        if (icon) {
            icon.className = theme === "light" ? "bi bi-moon-stars-fill" : "bi bi-sun-fill";
        }
    }

    const savedTheme = localStorage.getItem(THEME_KEY) || "dark";
    applyTheme(savedTheme);

    document.addEventListener("DOMContentLoaded", () => {
        applyTheme(localStorage.getItem(THEME_KEY) || "dark");
        const toggleBtn = document.getElementById("themeToggleBtn");
        if (toggleBtn && !toggleBtn.dataset.cmBound) {
            toggleBtn.dataset.cmBound = "1";
            toggleBtn.addEventListener("click", () => {
                const current = document.documentElement.getAttribute("data-theme") || "dark";
                const next = current === "dark" ? "light" : "dark";
                localStorage.setItem(THEME_KEY, next);
                applyTheme(next);
            });
        }
    });

    // Preserve user scroll position across DOM updates or focus changes
    window.preserveScroll = function (fn) {
        const sx = window.scrollX;
        const sy = window.scrollY;
        const result = fn();
        requestAnimationFrame(() => {
            if (Math.abs(window.scrollY - sy) > 2 || Math.abs(window.scrollX - sx) > 2) {
                window.scrollTo({ left: sx, top: sy, behavior: "auto" });
            }
        });
        return result;
    };

    // Debounce helper
    window.debounce = function (fn, delay = 200) {
        let timer = null;
        return function (...args) {
            if (timer) clearTimeout(timer);
            timer = setTimeout(() => fn.apply(this, args), delay);
        };
    };

    // Prevent duplicate clicks and button width jumping during async actions
    window.withButtonLock = async function (btn, asyncFn, loadingLabel) {
        if (!btn) return asyncFn();
        if (btn.dataset.cmBusy === "1") return;

        btn.dataset.cmBusy = "1";
        const origDisabled = btn.disabled;
        const origHtml = btn.innerHTML;
        const origMinWidth = btn.style.minWidth;
        const rect = btn.getBoundingClientRect();
        if (rect.width > 0) {
            btn.style.minWidth = `${Math.ceil(rect.width)}px`;
        }
        btn.disabled = true;
        const spinnerHtml = `<span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span>`;
        btn.innerHTML = loadingLabel ? `${spinnerHtml} <span class="ms-1">${window.escapeHtml(loadingLabel)}</span>` : spinnerHtml;

        try {
            return await asyncFn();
        } finally {
            btn.disabled = origDisabled;
            btn.innerHTML = origHtml;
            btn.style.minWidth = origMinWidth;
            delete btn.dataset.cmBusy;
        }
    };

    // CSRF cookie helper
    window.getCookie = function (name) {
        let cookieValue = null;
        if (document.cookie && document.cookie !== "") {
            const cookies = document.cookie.split(";");
            for (let i = 0; i < cookies.length; i++) {
                const cookie = cookies[i].trim();
                if (cookie.substring(0, name.length + 1) === name + "=") {
                    cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                    break;
                }
            }
        }
        return cookieValue;
    };

    window.cmFetch = async function (url, options = {}) {
        const method = (options.method || "GET").toUpperCase();
        const headers = Object.assign(
            { "Content-Type": "application/json" },
            options.headers || {}
        );
        if (!["GET", "HEAD", "OPTIONS", "TRACE"].includes(method)) {
            const csrf = window.getCookie("csrftoken");
            if (csrf) {
                headers["X-CSRFToken"] = csrf;
            }
        }
        const response = await fetch(url, Object.assign({}, options, { headers }));
        let data = {};
        try {
            data = await response.json();
        } catch (e) {
            data = {};
        }
        if (!response.ok) {
            const msg = data.detail || data.error || "Request failed.";
            throw new Error(msg);
        }
        return data;
    };

    // Toast notification helper
    window.showToast = function (message, type = "info") {
        const container = document.getElementById("cmToastContainer");
        if (!container) return;

        const colorMap = {
            success: "text-bg-success",
            danger: "text-bg-danger",
            warning: "text-bg-warning",
            info: "text-bg-dark border border-secondary",
        };
        const toastEl = document.createElement("div");
        toastEl.className = `toast align-items-center ${colorMap[type] || colorMap.info}`;
        toastEl.setAttribute("role", "alert");
        toastEl.innerHTML = `
            <div class="d-flex">
                <div class="toast-body">${window.escapeHtml(message)}</div>
                <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast" aria-label="Close"></button>
            </div>
        `;
        container.appendChild(toastEl);
        const toast = new bootstrap.Toast(toastEl, { delay: 3600 });
        toastEl.addEventListener("hidden.bs.toast", () => toastEl.remove());
        toast.show();
    };

    // Confirmation modal helper (prevents focus-return scroll jumps on mobile)
    window.showConfirmModal = function ({ title, body, confirmText = "Confirm", confirmClass = "btn-danger", onConfirm }) {
        const modalEl = document.getElementById("cmConfirmModal");
        if (!modalEl) {
            if (window.confirm(body)) onConfirm();
            return;
        }
        const savedScrollX = window.scrollX;
        const savedScrollY = window.scrollY;
        document.getElementById("cmConfirmTitle").textContent = title || "Confirm Action";
        document.getElementById("cmConfirmBody").textContent = body || "Are you sure?";
        const okBtn = document.getElementById("cmConfirmBtn");
        const newBtn = okBtn.cloneNode(true);
        newBtn.textContent = confirmText;
        newBtn.className = `btn ${confirmClass}`;
        okBtn.parentNode.replaceChild(newBtn, okBtn);

        // focus:false prevents Bootstrap from auto-focusing & scrolling viewport on mobile
        const modal = bootstrap.Modal.getOrCreateInstance(modalEl, { focus: false });
        const restoreScrollHandler = () => {
            modalEl.removeEventListener("hidden.bs.modal", restoreScrollHandler);
            requestAnimationFrame(() => {
                window.scrollTo({ left: savedScrollX, top: savedScrollY, behavior: "auto" });
            });
        };
        modalEl.addEventListener("hidden.bs.modal", restoreScrollHandler);

        newBtn.addEventListener("click", () => {
            modal.hide();
            if (typeof onConfirm === "function") {
                onConfirm();
            }
        });
        modal.show();
    };

    window.escapeHtml = function (str) {
        return String(str)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#039;");
    };
})();
