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

    // Preview: copy the corrected English translation into the {{en|1=...}}
    // part of the file description, and take English out when unticked.
    const $wikitext = document.getElementById('wikitext');
    const $english = document.getElementById('english');
    const $help = document.getElementById('englishSyncHelp');
    const toWiki = (text) => text.split(/\r?\n/)
        .map((line) => line.replace(/\s+/g, ' ').trim()
            .replace(/\|/g, '&#124;').replace(/\{\{/g, '&#123;&#123;')
            .replace(/\}\}/g, '&#125;&#125;').replace(/\[\[/g, '&#91;&#91;')
            .replace(/\]\]/g, '&#93;&#93;'))
        .filter((line) => line).join('<br />\n');
    let last = $english ? toWiki($english.value) : '';
    if ($english && $wikitext) {
        $english.addEventListener('input', () => {
            const next = toWiki($english.value);
            const oldBlock = '{{en|1=' + last + '}}';
            if (last && next && $wikitext.value.includes(oldBlock)) {
                $wikitext.value = $wikitext.value.replace(oldBlock, '{{en|1=' + next + '}}');
                last = next;
                if ($help) { $help.textContent = ''; }
            } else if ($help) {
                $help.textContent = 'This change could not be copied into the file description '
                    + '(it was edited there). Please edit the English text there.';
            }
        });
    }
    // English caption and English description each have a tick box.
    const setPart = ($box) => {
        const $part = document.getElementById($box.dataset.part);
        if (!$part) { return; }
        $part.classList.toggle('is-disabled-block', !$box.checked);
        $part.querySelectorAll('input:not([type="checkbox"]), textarea').forEach((el) => {
            el.disabled = !$box.checked;
        });
    };
    const $addCaption = document.getElementById('addEnglishCaption');
    if ($addCaption) {
        $addCaption.addEventListener('change', () => setPart($addCaption));
    }
    const $addDescription = document.getElementById('addEnglishDescription');
    if ($addDescription && $wikitext) {
        const englishBlock = /(?:<br\s*\/?>\s*\n?|[ \t]+)?\{\{en\|1=[^{}]*\}\}/g;
        let withEnglish = null;   // the description before English was taken out
        let withoutEnglish = null;
        $addDescription.addEventListener('change', () => {
            setPart($addDescription);
            if (!$addDescription.checked) {
                withEnglish = $wikitext.value;
                $wikitext.value = $wikitext.value.replace(englishBlock, '');
                withoutEnglish = $wikitext.value;
            } else if (withEnglish !== null && $wikitext.value === withoutEnglish) {
                $wikitext.value = withEnglish;   // nothing edited meanwhile: put it back
            } else if (withEnglish !== null && $help) {
                $help.textContent = 'The file description was edited while English was off, so the English '
                    + 'text was not put back. Add it there, or reload the page to start again.';
            }
        });
    }

    // Preview: a last reminder before a single upload.
    const $single = document.getElementById('uploadForm');
    if ($single && document.querySelector('.upload-notice')) {
        $single.addEventListener('submit', (e) => {
            if ($single.dataset.loggedIn !== '1') { return; }  // the login comes first
            if (!confirm('Upload this file to Wikimedia Commons?\n\nIt is uploaded with your Wikimedia '
                + 'account, and you are responsible for it: check the license, the copyright of the '
                + 'object and the description first.')) { e.preventDefault(); }
        });
    }

    // Preview: tick images and upload them one by one, showing how each went.
    const $many = document.getElementById('uploadMany');
    if ($many) {
        const $form = document.getElementById('uploadForm');
        const $button = document.getElementById('uploadSelected');
        const boxes = () => [...$many.querySelectorAll('input.upload-pick')];
        const picked = () => boxes().filter((b) => b.checked && !b.disabled).map((b) => Number(b.value));
        const refresh = () => {
            if (!$button || $button.dataset.running) { return; }
            const n = picked().length;
            $button.querySelector('.upload-selected-label').textContent =
                n === 1 ? 'Upload 1 selected image' : `Upload ${n} selected images`;
            if (!$button.title) { $button.disabled = n === 0; }
        };
        $many.querySelectorAll('[data-pick]').forEach(($link) => {
            $link.addEventListener('click', (e) => {
                e.preventDefault();
                const how = $link.dataset.pick;
                boxes().forEach((b) => {
                    if (b.disabled) { return; }
                    b.checked = how === 'all' || (how === 'current' && b.value === $many.dataset.current);
                });
                refresh();
            });
        });
        boxes().forEach((b) => b.addEventListener('change', refresh));
        refresh();

        if ($button && $form) {
            $button.addEventListener('click', async () => {
                const targets = picked();
                if (!targets.length) { return; }
                if (!confirm(`Upload ${targets.length} file${targets.length > 1 ? 's' : ''} to Wikimedia Commons?\n\n`
                    + 'The files are uploaded with your Wikimedia account, and you are responsible for them: '
                    + 'check the license, the copyright of the object and the descriptions first.')) { return; }
                $button.dataset.running = '1';
                $button.disabled = true;
                $button.classList.add('is-loading');
                $form.querySelectorAll('button').forEach((b) => { b.disabled = true; });
                boxes().forEach((b) => { b.disabled = true; });
                let done = 0;
                for (const target of targets) {
                    const $row = $many.querySelector(`li[data-image="${target}"]`);
                    const $state = $row && $row.querySelector('.upload-state');
                    const show = (cls, text, href, message) => {
                        if (!$state) { return; }
                        $state.className = `upload-state tag ${cls}`;
                        $state.textContent = text;
                        if (href) {
                            const a = document.createElement('a');
                            a.href = href; a.target = '_blank'; a.rel = 'noopener';
                            a.textContent = 'open on Commons';
                            a.className = 'is-size-7 ml-1';
                            $state.after(a);
                        }
                        if (message) {
                            const m = document.createElement('span');
                            m.className = 'is-size-7 ml-1 upload-message';
                            m.textContent = message;
                            $state.after(m);
                        }
                    };
                    show('is-info is-light', 'uploading…');
                    let data;
                    try {
                        const response = await fetch($many.dataset.url + target, {
                            method: 'POST', body: new FormData($form), credentials: 'same-origin'});
                        data = await response.json();
                    } catch (e) {
                        data = {status: 'failed', message: 'No answer from the server: ' + e};
                    }
                    if (data.status === 'success') {
                        done += 1;
                        show('is-success', 'uploaded', data.commons_url, data.sdc_warning || '');
                        const $name = $row && $row.querySelector('.upload-name');
                        if ($name && data.filename) { $name.textContent = data.filename; }
                    } else {
                        show(data.status === 'skipped' ? 'is-warning is-light' : 'is-danger is-light',
                             data.status, null, data.message || '');
                        if (data.status === 'login' || data.status === 'refused') { break; }
                    }
                }
                $button.classList.remove('is-loading');
                $button.querySelector('.upload-selected-label').textContent =
                    `${done} of ${targets.length} uploaded`;
            });
        }
    }

    // Search forms: an unticked "Free licenses only" switch sends free=0.
    document.querySelectorAll('input[name="free"][type="checkbox"]').forEach(($box) => {
        const $off = $box.form && $box.form.querySelector('input[name="free"][type="hidden"]');
        const sync = () => { if ($off) { $off.disabled = $box.checked; } };
        $box.addEventListener('change', sync);
        sync();
    });
});
