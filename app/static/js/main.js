document.addEventListener('DOMContentLoaded', () => {
    // Close notifications
    (document.querySelectorAll('.notification .delete') || []).forEach(($delete) => {
        $delete.addEventListener('click', () => {
            $delete.parentNode.remove();
        });
    });

    // Auto-close success notifications after 5 seconds
    setTimeout(() => {
        (document.querySelectorAll('.notification.is-success') || []).forEach(($notification) => {
            $notification.style.opacity = '0';
            setTimeout(() => $notification.remove(), 300);
        });
    }, 5000);

    // Mobile menu toggle (if you add one later)
    const $navbarBurgers = Array.prototype.slice.call(document.querySelectorAll('.navbar-burger'), 0);
    if ($navbarBurgers.length > 0) {
        $navbarBurgers.forEach(el => {
            el.addEventListener('click', () => {
                const target = el.dataset.target;
                const $target = document.getElementById(target);
                el.classList.toggle('is-active');
                $target.classList.toggle('is-active');
            });
        });
    }

    // Dark / light mode: remember the choice in this browser.
    const $toggle = document.getElementById('themeToggle');
    if ($toggle) {
        $toggle.addEventListener('click', () => {
            const root = document.documentElement;
            const next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
            root.setAttribute('data-theme', next);
            try { localStorage.setItem('theme', next); } catch (e) { /* private mode */ }
        });
    }

    // Search forms: an unticked "Free licenses only" switch sends free=0.
    document.querySelectorAll('input[name="free"][type="checkbox"]').forEach(($box) => {
        const $off = $box.form && $box.form.querySelector('input[name="free"][type="hidden"]');
        const sync = () => { if ($off) { $off.disabled = $box.checked; } };
        $box.addEventListener('change', sync);
        sync();
    });
});
