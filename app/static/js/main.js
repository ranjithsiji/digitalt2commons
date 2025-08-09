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
});