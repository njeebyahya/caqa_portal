/* ============================================================================
   CAQA PORTAL — GLASSMORPHISM INTERACTION & THEME ENGINE (v1.0)
   Zero-dependency progressive enhancement.
   Safety Guarantees:
     - Never modifies form fields, CSRF tokens, or business actions
     - Never breaks Django multi-submit buttons (name="action" value="...")
     - Never interferes with smart_autofill*.js
     - Protects Bootstrap Modals from backdrop-filter stacking-context traps
   ============================================================================ */
(function () {
    'use strict';

    var STORAGE_KEY = 'caqa_portal_theme';

    function resolveInitialTheme() {
        try {
            var saved = window.localStorage.getItem(STORAGE_KEY);
            if (saved === 'dark' || saved === 'light') {
                return saved;
            }
        } catch (e) {}
        return 'light';
    }

    function applyTheme(theme, persist) {
        var resolved = theme === 'dark' ? 'dark' : 'light';
        var root = document.documentElement;
        root.setAttribute('data-caqa-theme', resolved);
        root.setAttribute('data-bs-theme', resolved);

        if (persist) {
            try {
                window.localStorage.setItem(STORAGE_KEY, resolved);
            } catch (e) {}
        }

        // Update all theme toggle buttons on the page
        var toggles = document.querySelectorAll('[data-caqa-theme-toggle]');
        toggles.forEach(function (btn) {
            var isDark = resolved === 'dark';
            btn.setAttribute('aria-pressed', isDark ? 'true' : 'false');
            btn.setAttribute('title', isDark ? 'التبديل إلى الوضع النهاري المضيء' : 'التبديل إلى الوضع الليلي الداكن');
            btn.setAttribute('aria-label', isDark ? 'التبديل إلى الوضع النهاري المضيء' : 'التبديل إلى الوضع الليلي الداكن');
            var icon = btn.querySelector('i');
            if (icon) {
                icon.className = isDark ? 'fa-solid fa-sun' : 'fa-solid fa-moon';
            }
        });

        // Notify listeners (e.g., Chart.js dashboards) cleanly
        try {
            window.dispatchEvent(new CustomEvent('caqa:themechange', { detail: { theme: resolved } }));
        } catch (e) {}
    }

    window.caqaTheme = {
        get: function () {
            return document.documentElement.getAttribute('data-caqa-theme') || 'light';
        },
        set: function (theme) {
            applyTheme(theme, true);
        },
        toggle: function () {
            applyTheme(this.get() === 'dark' ? 'light' : 'dark', true);
        }
    };

    // Apply immediately if head bootstrap didn't already run
    applyTheme(document.documentElement.getAttribute('data-caqa-theme') || resolveInitialTheme(), false);

    document.addEventListener('DOMContentLoaded', function () {
        // 1. Sync theme toggle buttons & wire click handlers
        applyTheme(window.caqaTheme.get(), false);
        document.querySelectorAll('[data-caqa-theme-toggle]').forEach(function (btn) {
            btn.addEventListener('click', function () {
                window.caqaTheme.toggle();
            });
        });

        // 2. Navbar scroll depth elevation (passive listener)
        var onScroll = function () {
            if (window.scrollY > 10) {
                document.body.classList.add('caqa-scrolled');
            } else {
                document.body.classList.remove('caqa-scrolled');
            }
        };
        onScroll();
        window.addEventListener('scroll', onScroll, { passive: true });

        // 3. Safe Modal Stacking-Context Guard
        // Moves non-form-wrapped modals to document.body before show so backdrop-filter
        // on any ancestor can never trap a modal behind .modal-backdrop.
        document.addEventListener('show.bs.modal', function (event) {
            var modal = event.target;
            if (!modal || modal.parentElement === document.body) return;
            // CRITICAL: Never hoist a modal if an enclosing <form> wraps it (would detach inputs from form!)
            if (modal.closest('form')) return;
            document.body.appendChild(modal);
        });

        // 4. Safe Button Loading Feedback on Form Submit
        // Preserves button[name][value] POST payload by never disabling before submit dispatch!
        var lastClickedSubmit = null;
        document.addEventListener('click', function (e) {
            var btn = e.target && e.target.closest ? e.target.closest('button[type="submit"], button:not([type]), input[type="submit"]') : null;
            if (btn && btn.form) {
                lastClickedSubmit = btn;
            }
        }, true);

        document.addEventListener('submit', function (e) {
            var form = e.target;
            if (!form || form.tagName !== 'FORM') return;
            // Respect custom JS validation or AJAX forms that called preventDefault()
            if (e.defaultPrevented) return;
            // Skip forms targeting a new tab / download / explicitly opted out
            if (form.target === '_blank' || form.hasAttribute('data-no-loading')) return;
            if (typeof form.checkValidity === 'function' && !form.checkValidity()) return;

            var submitter = e.submitter || (lastClickedSubmit && lastClickedSubmit.form === form ? lastClickedSubmit : null);
            if (!submitter || submitter.tagName !== 'BUTTON') return;
            if (submitter.hasAttribute('data-no-loading') || submitter.getAttribute('formtarget') === '_blank') return;

            // Defer visual spinner class to next tick so browser dispatches full POST payload (including button name/value)
            window.setTimeout(function () {
                if (!e.defaultPrevented) {
                    submitter.classList.add('caqa-btn-loading');
                }
            }, 0);
        });

        // Reset any loading buttons when returning via browser Back/Forward cache (bfcache)
        window.addEventListener('pageshow', function () {
            document.querySelectorAll('.caqa-btn-loading').forEach(function (el) {
                el.classList.remove('caqa-btn-loading');
            });
        });
    });
})();
