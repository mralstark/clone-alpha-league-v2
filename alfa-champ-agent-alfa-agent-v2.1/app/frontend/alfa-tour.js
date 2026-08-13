(function () {
    'use strict';

    let activeTour = null;

    function createElement(tag, className, parent) {
        const element = document.createElement(tag);
        if (className) element.className = className;
        if (parent) parent.appendChild(element);
        return element;
    }

    function injectStyles() {
        if (document.getElementById('alfaTourStyles')) return;
        const style = createElement('style');
        style.id = 'alfaTourStyles';
        style.textContent = `
            .alfa-tour-shade { position: fixed; z-index: 9990; background: rgba(11, 12, 16, .74); backdrop-filter: blur(1.5px); pointer-events: none; transition: all .24s ease; }
            .alfa-tour-ring { position: fixed; z-index: 9991; border: 3px solid #EF3124; border-radius: 18px; box-shadow: 0 0 0 6px rgba(239,49,36,.18), 0 14px 42px rgba(0,0,0,.24); pointer-events: none; transition: all .24s ease; }
            .alfa-tour-tip { position: fixed; z-index: 9993; width: min(360px, calc(100vw - 28px)); border-radius: 20px; background: #fff; color: #1A1A1A; padding: 18px; box-shadow: 0 24px 70px rgba(0,0,0,.32); font-family: Inter, sans-serif; animation: alfaTourIn .22s ease-out; }
            .alfa-tour-tip::before { content: ''; position: absolute; width: 16px; height: 16px; background: #fff; transform: rotate(45deg); }
            .alfa-tour-tip[data-side='bottom']::before { top: -8px; left: var(--arrow-x, 28px); }
            .alfa-tour-tip[data-side='top']::before { bottom: -8px; left: var(--arrow-x, 28px); }
            .alfa-tour-kicker { color: #EF3124; font-size: 10px; line-height: 1; font-weight: 800; letter-spacing: .14em; text-transform: uppercase; }
            .alfa-tour-title { margin-top: 8px; font-size: 20px; line-height: 1.2; font-weight: 800; }
            .alfa-tour-copy { margin-top: 9px; color: #5F6673; font-size: 13px; line-height: 1.5; }
            .alfa-tour-footer { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-top: 16px; }
            .alfa-tour-dots { display: flex; gap: 5px; }
            .alfa-tour-dot { width: 6px; height: 6px; border-radius: 999px; background: #D1D5DB; }
            .alfa-tour-dot.active { width: 18px; background: #EF3124; }
            .alfa-tour-button { border: 0; border-radius: 12px; background: #EF3124; color: white; padding: 10px 14px; font: 800 12px/1 Inter, sans-serif; cursor: pointer; }
            .alfa-tour-action { display: inline-flex; align-items: center; gap: 7px; color: #EF3124; font-size: 12px; font-weight: 800; }
            .alfa-tour-action::before { content: '➜'; font-size: 17px; animation: alfaTourArrow .8s ease-in-out infinite alternate; }
            @keyframes alfaTourIn { from { opacity: 0; transform: translateY(8px) scale(.98); } }
            @keyframes alfaTourArrow { to { transform: translateX(5px); } }
            @media (prefers-reduced-motion: reduce) { .alfa-tour-tip, .alfa-tour-action::before { animation: none; } }
        `;
        document.head.appendChild(style);
    }

    function start(options) {
        destroy();
        injectStyles();
        const steps = (options.steps || []).filter((step) => document.querySelector(step.target));
        if (!steps.length) {
            if (options.onFinish) options.onFinish();
            return;
        }

        const root = createElement('div');
        root.id = 'alfaTourRoot';
        root.setAttribute('role', 'dialog');
        root.setAttribute('aria-modal', 'true');
        const shades = ['top', 'right', 'bottom', 'left'].map(() => createElement('div', 'alfa-tour-shade', root));
        const ring = createElement('div', 'alfa-tour-ring', root);
        const tip = createElement('aside', 'alfa-tour-tip', root);
        document.body.appendChild(root);

        activeTour = { options, steps, index: 0, root, shades, ring, tip, target: null };

        const blockOutside = (event) => {
            if (!activeTour) return;
            const step = activeTour.steps[activeTour.index];
            const target = activeTour.target;
            const inTip = activeTour.tip.contains(event.target);
            const inTarget = target && (target === event.target || target.contains(event.target));
            const expectedType = step.action === 'input' ? 'input' : 'click';

            if (inTip) return;
            if (inTarget && step.action && event.type === expectedType) {
                if (step.onAction) step.onAction(event, target);
                window.setTimeout(next, 0);
                return;
            }
            event.preventDefault();
            event.stopImmediatePropagation();
        };
        activeTour.blockOutside = blockOutside;
        document.addEventListener('click', blockOutside, true);
        document.addEventListener('input', blockOutside, true);
        window.addEventListener('resize', position, { passive: true });
        window.addEventListener('scroll', position, { passive: true, capture: true });
        show(0);
    }

    function show(index) {
        if (!activeTour) return;
        activeTour.index = index;
        const step = activeTour.steps[index];
        const target = document.querySelector(step.target);
        if (!target) return next();
        activeTour.target = target;
        target.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'center' });

        const dots = activeTour.steps.map((_, dotIndex) => `<span class="alfa-tour-dot ${dotIndex === index ? 'active' : ''}"></span>`).join('');
        const control = step.action
            ? `<span class="alfa-tour-action">${step.actionLabel || 'Нажмите подсвеченный элемент'}</span>`
            : `<button type="button" class="alfa-tour-button" data-tour-next>${step.buttonLabel || (index === activeTour.steps.length - 1 ? 'Готово' : 'Дальше')}</button>`;
        activeTour.tip.innerHTML = `
            <div class="alfa-tour-kicker">Обучение · ${index + 1}/${activeTour.steps.length}</div>
            <div class="alfa-tour-title">${step.title}</div>
            <div class="alfa-tour-copy">${step.text}</div>
            <div class="alfa-tour-footer"><div class="alfa-tour-dots">${dots}</div>${control}</div>`;
        const button = activeTour.tip.querySelector('[data-tour-next]');
        if (button) button.addEventListener('click', next);
        window.requestAnimationFrame(position);
    }

    function position() {
        if (!activeTour || !activeTour.target) return;
        const padding = 7;
        const viewportWidth = window.innerWidth;
        const viewportHeight = window.innerHeight;
        const raw = activeTour.target.getBoundingClientRect();
        const rect = {
            top: Math.max(6, raw.top - padding),
            left: Math.max(6, raw.left - padding),
            right: Math.min(viewportWidth - 6, raw.right + padding),
            bottom: Math.min(viewportHeight - 6, raw.bottom + padding),
        };
        const [top, right, bottom, left] = activeTour.shades;
        Object.assign(top.style, { top: '0', left: '0', right: '0', height: `${rect.top}px` });
        Object.assign(bottom.style, { top: `${rect.bottom}px`, left: '0', right: '0', bottom: '0' });
        Object.assign(left.style, { top: `${rect.top}px`, left: '0', width: `${rect.left}px`, height: `${Math.max(0, rect.bottom - rect.top)}px` });
        Object.assign(right.style, { top: `${rect.top}px`, left: `${rect.right}px`, right: '0', height: `${Math.max(0, rect.bottom - rect.top)}px` });
        Object.assign(activeTour.ring.style, {
            top: `${rect.top}px`,
            left: `${rect.left}px`,
            width: `${Math.max(0, rect.right - rect.left)}px`,
            height: `${Math.max(0, rect.bottom - rect.top)}px`,
        });

        const tipRect = activeTour.tip.getBoundingClientRect();
        const roomBelow = viewportHeight - rect.bottom;
        const side = roomBelow >= tipRect.height + 22 || rect.top < tipRect.height + 22 ? 'bottom' : 'top';
        const desiredLeft = rect.left + (rect.right - rect.left) / 2 - tipRect.width / 2;
        const tipLeft = Math.min(viewportWidth - tipRect.width - 14, Math.max(14, desiredLeft));
        const tipTop = side === 'bottom'
            ? Math.min(viewportHeight - tipRect.height - 10, rect.bottom + 14)
            : Math.max(10, rect.top - tipRect.height - 14);
        activeTour.tip.dataset.side = side;
        activeTour.tip.style.left = `${tipLeft}px`;
        activeTour.tip.style.top = `${tipTop}px`;
        const arrowX = Math.min(tipRect.width - 30, Math.max(22, (rect.left + rect.right) / 2 - tipLeft - 8));
        activeTour.tip.style.setProperty('--arrow-x', `${arrowX}px`);
    }

    function next() {
        if (!activeTour) return;
        const nextIndex = activeTour.index + 1;
        if (nextIndex < activeTour.steps.length) return show(nextIndex);
        const onFinish = activeTour.options.onFinish;
        destroy();
        if (onFinish) onFinish();
    }

    function destroy() {
        if (!activeTour) return;
        document.removeEventListener('click', activeTour.blockOutside, true);
        document.removeEventListener('input', activeTour.blockOutside, true);
        window.removeEventListener('resize', position);
        window.removeEventListener('scroll', position, true);
        activeTour.root.remove();
        activeTour = null;
    }

    window.AlfaTour = Object.freeze({ start, destroy });
})();
