(function () {
    'use strict';

    const api = window.AlfaLigaApi;
    if (!api) return;
    if (!api.hasBusinessId()) {
        window.location.replace('alfa-reg.html');
        return;
    }

    const metricsGrid = document.getElementById('leagueMetricsGrid');
    const missionsContainer = document.getElementById('leagueMissions');
    const activeSprintSection = document.getElementById('activeSprintSection');
    const leaderboardCard = document.getElementById('leagueLeaderboardCard');
    const storiesStrip = document.getElementById('storiesStrip');
    const storyModal = document.getElementById('storyModal');
    const storyModalCard = document.getElementById('storyModalCard');
    const storyModalContent = document.getElementById('storyModalContent');
    const storyProgress = document.getElementById('storyProgress');
    const storyClose = document.getElementById('storyClose');
    const storyPrev = document.getElementById('storyPrev');
    const storyNext = document.getElementById('storyNext');
    const collaborationSearch = document.getElementById('collaborationSearch');
    const collaborationFilter = document.getElementById('collaborationFilter');
    const createCollaboration = document.getElementById('createCollaboration');
    const collaborationModal = document.getElementById('collaborationModal');
    const collaborationForm = document.getElementById('collaborationForm');
    const collaborationClose = document.getElementById('collaborationClose');
    const collaborationError = document.getElementById('collaborationError');
    const startTourButton = document.getElementById('startTourButton');

    const palettes = {
        purple: 'linear-gradient(145deg, #2E1065, #6D28D9)',
        orange: 'linear-gradient(145deg, #9A3412, #F97316)',
        red: 'linear-gradient(145deg, #991B1B, #EF3124)',
        green: 'linear-gradient(145deg, #14532D, #16A34A)',
        blue: 'linear-gradient(145deg, #1E3A8A, #2563EB)',
    };
    const missionPalettes = {
        blue: ['from-[#DDF1FF]', 'to-[#BFE3FF]', 'text-blue-600'],
        green: ['from-[#D1F2EB]', 'to-[#A3E4D7]', 'text-green-700'],
        purple: ['from-[#F3E8FF]', 'to-[#E9D5FF]', 'text-purple-700'],
        orange: ['from-[#FFF3E0]', 'to-[#FFE0B2]', 'text-orange-700'],
    };

    let workspace = null;
    let experiments = [];
    let stories = [];
    let storyIndex = 0;
    let progressTimer = null;
    let filterCollaborations = false;
    let searchTimer = null;
    const tourKey = `alfaLigaProductTourV4:${api.businessId}`;

    const storyTypeLabels = {
        INSIGHT: 'Инсайт',
        MISSION: 'Идея спринта',
        OFFER: 'Бонус',
        COLLABORATION: 'Коллаборация',
        EXPERIMENT: 'Мой спринт',
    };

    function escapeHtml(value) {
        return String(value ?? '')
            .replaceAll('&', '&amp;')
            .replaceAll('<', '&lt;')
            .replaceAll('>', '&gt;')
            .replaceAll('"', '&quot;')
            .replaceAll("'", '&#039;');
    }

    function formatMetric(metric) {
        const value = Number(metric.value || 0);
        if (metric.format === 'currency') return api.formatCurrency(value);
        if (metric.format === 'percent') return api.formatPercent(value);
        if (metric.format === 'ratio') return `${value.toLocaleString('ru-RU', { maximumFractionDigits: 1 })}×`;
        return `${value.toLocaleString('ru-RU', { maximumFractionDigits: 1 })}${metric.unit ? ` ${metric.unit}` : ''}`;
    }

    function renderMetrics() {
        metricsGrid.innerHTML = workspace.metrics.map((metric) => `
            <article class="bg-white rounded-2xl p-4 shadow-soft border border-white hover:border-red-100 transition" title="${escapeHtml(metric.description)}">
                <div class="text-[10px] font-extrabold uppercase tracking-wider text-gray-400 truncate">${escapeHtml(metric.label)}</div>
                <div class="text-lg md:text-xl font-extrabold mt-2 truncate">${escapeHtml(formatMetric(metric))}</div>
                <div class="text-[10px] font-bold text-green-600 mt-2">${escapeHtml(metric.source)} · ${Math.round(metric.confidence * 100)}%</div>
            </article>`).join('');
        document.getElementById('industryBadge').textContent = workspace.industry_label;
        document.getElementById('industrySubtitle').textContent = `${workspace.business_name} · ${workspace.industry_short_label}`;
    }

    function missionProgress(mission) {
        const lowerIsBetter = /сниз/i.test(mission.description);
        if (lowerIsBetter) return Math.min(100, Math.max(4, (mission.target / mission.current) * 100));
        return Math.min(100, Math.max(4, (mission.current / mission.target) * 100));
    }

    function missionValue(value, format) {
        if (format === 'currency') return api.formatCurrency(value);
        if (format === 'percent') return `${Number(value).toLocaleString('ru-RU', { maximumFractionDigits: 1 })}%`;
        return Number(value).toLocaleString('ru-RU', { maximumFractionDigits: 1 });
    }

    function renderMissions() {
        missionsContainer.innerHTML = workspace.missions.map((mission) => {
            const palette = missionPalettes[mission.palette] || missionPalettes.blue;
            const progress = missionProgress(mission);
            const prompt = encodeURIComponent(mission.description);
            return `<a href="alfa-assistant.html?prompt=${prompt}" class="block bg-gradient-to-br ${palette[0]} ${palette[1]} rounded-[24px] p-5 shadow-soft relative overflow-hidden card-hover group">
                <div class="flex justify-between items-start gap-3"><div class="min-w-0"><div class="text-[10px] font-extrabold uppercase tracking-[0.12em] ${palette[2]}">Цель Лиги · +${mission.reward_points} А</div><h3 class="text-xl font-extrabold mt-1 pr-12">${escapeHtml(mission.title)}</h3></div><div class="w-10 h-10 rounded-full bg-white/70 flex items-center justify-center text-xl shrink-0">${escapeHtml(mission.emoji)}</div></div>
                <p class="text-sm text-gray-700 font-medium mt-3 pr-5">${escapeHtml(mission.description)}</p>
                <div class="mt-4"><div class="flex justify-between text-xs font-bold mb-2"><span>${escapeHtml(missionValue(mission.current, mission.format))} / ${escapeHtml(missionValue(mission.target, mission.format))}</span><span>${Math.round(progress)}%</span></div><div class="h-2 w-full bg-white/60 rounded-full overflow-hidden"><div class="h-full bg-alfa-dark rounded-full progress-bar-fill" style="width:${progress}%"></div></div></div>
                <div class="mt-4 flex items-center justify-between text-xs font-extrabold"><span>Смоделировать путь</span><i class="fa-solid fa-arrow-right group-hover:translate-x-1 transition-transform"></i></div>
            </a>`;
        }).join('');
    }

    function renderActiveSprint() {
        const experiment = experiments.find((item) => !['COMPLETED', 'STOPPED'].includes(item.status));
        if (!experiment) {
            activeSprintSection.classList.add('hidden');
            activeSprintSection.innerHTML = '';
            return;
        }
        const statusLabels = {
            DRAFT: 'Принят',
            PREPARING: 'Подготовка',
            READY: 'Готов к запуску',
            RUNNING: 'В работе',
        };
        const statusIndex = { DRAFT: 0, PREPARING: 1, READY: 2, RUNNING: 3 }[experiment.status] ?? 0;
        const required = experiment.execution_plan.filter((task) => task.required);
        const done = required.filter((task) => task.status === 'DONE').length;
        const taskProgress = required.length ? Math.round(done / required.length * 100) : 0;
        const lifecycleProgress = [12, Math.max(28, taskProgress * 0.65), 76, 88][statusIndex];
        const nextTask = experiment.execution_plan.find((task) => task.status !== 'DONE');
        const expected = Number(experiment.forecast.expected_profit_delta || 0);
        activeSprintSection.classList.remove('hidden');
        activeSprintSection.innerHTML = `
            <a href="alfa-assistant.html?experiment=${encodeURIComponent(experiment.experiment_id)}" class="block rounded-[26px] bg-gradient-to-br from-[#191919] via-[#2B1715] to-[#5B1712] text-white p-5 shadow-[0_18px_45px_rgba(35,15,12,.24)] relative overflow-hidden group">
                <div class="absolute -right-10 -top-12 w-40 h-40 rounded-full bg-alfa-red/25 blur-2xl"></div>
                <div class="relative z-10">
                    <div class="flex items-center justify-between gap-3"><div class="text-[10px] font-extrabold tracking-[0.14em] uppercase text-red-300">Активный спринт</div><span class="rounded-full bg-white/10 border border-white/10 px-3 py-1 text-[10px] font-extrabold">${escapeHtml(statusLabels[experiment.status] || experiment.status)}</span></div>
                    <h3 class="text-xl font-extrabold mt-2 leading-tight">${escapeHtml(experiment.action.title)}</h3>
                    <div class="grid grid-cols-3 gap-2 mt-4 text-xs"><div class="rounded-xl bg-white/[0.08] p-2.5"><span class="text-white/45 block">Эффект P50</span><b class="block mt-1">${escapeHtml(api.formatCurrency(experiment.forecast.p50 || expected))}</b></div><div class="rounded-xl bg-white/[0.08] p-2.5"><span class="text-white/45 block">Срок</span><b class="block mt-1">${experiment.action.duration_days} дней</b></div><div class="rounded-xl bg-white/[0.08] p-2.5"><span class="text-white/45 block">Чек-лист</span><b class="block mt-1">${done}/${required.length}</b></div></div>
                    <div class="mt-4"><div class="flex justify-between text-[10px] font-bold text-white/55 mb-2"><span>Принят</span><span>Подготовка</span><span>Запуск</span><span>Итог</span></div><div class="h-2 rounded-full bg-white/10 overflow-hidden"><div class="h-full rounded-full bg-gradient-to-r from-alfa-red to-orange-400 progress-bar-fill" style="width:${lifecycleProgress}%"></div></div></div>
                    <div class="mt-4 rounded-xl bg-white/[0.08] p-3 flex items-center justify-between gap-3"><div class="min-w-0"><span class="text-[10px] text-white/45 uppercase font-extrabold">Следующее действие</span><b class="block text-xs mt-1 truncate">${escapeHtml(nextTask ? nextTask.title : 'Открыть результат')}</b></div><i class="fa-solid fa-arrow-right text-red-300 group-hover:translate-x-1 transition-transform"></i></div>
                </div>
            </a>`;
    }

    function trendIcon(trend) {
        if (trend === 'UP') return '<i class="fa-solid fa-arrow-up text-green-500 text-[10px]"></i>';
        if (trend === 'DOWN') return '<i class="fa-solid fa-arrow-down text-red-500 text-[10px]"></i>';
        return '<i class="fa-solid fa-minus text-gray-300 text-[10px]"></i>';
    }

    function renderLeaderboard() {
        const regular = workspace.leaderboard.filter((item) => !item.is_current);
        const current = workspace.leaderboard.find((item) => item.is_current);
        leaderboardCard.innerHTML = `
            <div class="flex justify-between items-end mb-4"><div><h2 class="text-2xl font-bold">Топ ${escapeHtml(workspace.industry_label)}</h2><p class="text-xs text-gray-400 mt-1">Сравнение только с вашей отраслью</p></div><span class="text-xs text-gray-400 font-medium uppercase mb-1">Баллы</span></div>
            <div class="flex flex-col gap-2">${regular.map((item) => `<div class="flex items-center justify-between p-2.5 rounded-xl hover:bg-gray-50 transition"><div class="flex items-center gap-3 min-w-0"><span class="font-bold text-gray-400 w-4 text-center">${item.rank}</span><div class="w-9 h-9 bg-gray-100 rounded-full flex items-center justify-center text-gray-500"><i class="fa-solid fa-store text-xs"></i></div><div class="min-w-0"><span class="font-semibold text-gray-800 block truncate">${escapeHtml(item.name)}</span><span class="text-[10px] text-gray-400">${escapeHtml(item.business_label)}</span></div></div><div class="flex items-center gap-3">${trendIcon(item.trend)}<b>${item.points}</b><div class="w-5 h-5 bg-alfa-red text-white rounded-full flex items-center justify-center text-[10px] font-bold">А</div></div></div>`).join('')}</div>
            <div class="flex justify-center py-3 opacity-30"><i class="fa-solid fa-ellipsis-vertical"></i></div>
            ${current ? `<div class="flex items-center justify-between p-3 rounded-xl bg-alfa-lightRed border border-red-100 shadow-sm"><div class="flex items-center gap-3 min-w-0"><span class="font-bold text-alfa-red w-4">${current.rank}</span><div class="w-10 h-10 bg-white rounded-full flex items-center justify-center text-alfa-red"><i class="fa-solid fa-user"></i></div><div class="min-w-0"><b class="block truncate">${escapeHtml(current.name)}</b><span class="text-[10px] text-alfa-red font-bold uppercase">Это вы · ${escapeHtml(current.business_label)}</span></div></div><div class="flex items-center gap-2">${trendIcon(current.trend)}<b class="text-lg text-alfa-red">${current.points}</b></div></div>` : ''}`;
    }

    function renderStories() {
        if (!stories.length) {
            storiesStrip.innerHTML = '<div class="w-full rounded-2xl bg-gray-50 p-6 text-center text-sm text-gray-500">Ничего не найдено. Попробуйте другой запрос или создайте свою story.</div>';
            return;
        }
        storiesStrip.innerHTML = stories.map((story, index) => `
            <button type="button" data-story-index="${index}" class="story-tile w-[138px] shrink-0 text-left group rounded-2xl border border-gray-100 bg-gray-50/70 p-3 hover:bg-white hover:border-red-100 hover:shadow-md transition">
                <div class="flex items-start justify-between gap-2"><div class="story-ring ${story.viewed ? 'viewed' : ''} w-[60px] h-[60px] rounded-full transition-transform"><div class="w-full h-full rounded-full bg-white p-[3px]"><div class="w-full h-full rounded-full flex items-center justify-center text-2xl" style="background:${palettes[story.palette] || palettes.purple}">${escapeHtml(story.emoji)}</div></div></div><span class="text-[9px] leading-none font-extrabold uppercase tracking-wide text-gray-400 mt-1">${story.viewed ? 'смотрели' : 'новое'}</span></div>
                <span class="block text-[9px] leading-none font-extrabold uppercase tracking-wide text-alfa-red mt-3">${escapeHtml(storyTypeLabels[story.story_type] || 'Story')}</span>
                <span class="block h-[32px] text-[11px] leading-[16px] font-bold mt-1 line-clamp-2 overflow-hidden">${escapeHtml(story.title)}</span>
            </button>`).join('');
    }

    function readTourState() {
        try {
            return JSON.parse(window.localStorage.getItem(tourKey)) || { phase: 'league' };
        } catch (_) {
            return { phase: 'league' };
        }
    }

    function writeTourPhase(phase) {
        window.localStorage.setItem(tourKey, JSON.stringify({ phase }));
    }

    function startLeagueTour(force = false) {
        if (!window.AlfaTour) return;
        if (force) writeTourPhase('league');
        if (readTourState().phase !== 'league') return;
        window.AlfaTour.start({
            steps: [
                { target: '#storiesSection', title: 'Ваш отраслевой радар', text: 'Stories показывают инсайты, идеи экспериментов и запросы на коллаборацию только для вашей ниши.' },
                { target: '#leagueMetricsGrid', title: 'Пульс бизнеса без ручного отчёта', text: 'Карточки собраны из банковских, CRM и demo-данных. Источник и уверенность всегда видны.' },
                { target: '#sprintColumn', title: 'Спринт — это проверяемая цель', text: 'Выберите цель Лиги, смоделируйте её и примите. После принятия здесь появится живой прогресс и следующий шаг.' },
                { target: '#aiModelingCard', title: 'Откройте Decision Lab', text: 'Здесь AI сравнит исходы, покажет P10/P50/P90 и соберёт безопасный план.', action: 'click', actionLabel: 'Нажмите «AI-Моделирование»', onAction: () => writeTourPhase('assistant') },
            ],
        });
    }

    async function loadStories() {
        const result = await api.getStories({
            query: collaborationSearch.value.trim(),
            storyType: filterCollaborations ? 'COLLABORATION' : '',
        });
        stories = result.items;
        renderStories();
    }

    function renderStoryModal() {
        const story = stories[storyIndex];
        if (!story) return;
        storyModalCard.style.background = palettes[story.palette] || palettes.purple;
        storyProgress.innerHTML = stories.map((_, index) => `<div class="h-1 bg-white/30 rounded-full flex-1 overflow-hidden"><div data-story-progress="${index}" class="h-full bg-white rounded-full" style="width:${index < storyIndex ? 100 : 0}%"></div></div>`).join('');
        const cta = story.is_own
            ? '<div class="mt-5 rounded-xl bg-white/15 px-4 py-3 text-center font-bold">Это ваш запрос — ждём отклики</div>'
            : story.responded
                ? '<div class="mt-5 rounded-xl bg-white/15 px-4 py-3 text-center font-bold"><i class="fa-solid fa-check mr-2"></i>Отклик отправлен</div>'
                : story.cta_label
                    ? `<button type="button" data-story-action="${escapeHtml(story.cta_action)}" class="mt-5 w-full rounded-xl bg-white text-gray-900 px-4 py-3.5 font-bold hover:bg-gray-100 transition relative z-20">${escapeHtml(story.cta_label)}</button>`
                    : '';
        const collabDetails = story.story_type === 'COLLABORATION'
            ? `<div class="mt-4 grid grid-cols-2 gap-2 text-xs"><div class="rounded-xl bg-black/15 p-3"><span class="opacity-70 block">Предлагает</span><b>${escapeHtml(story.payload.offer || '—')}</b></div><div class="rounded-xl bg-black/15 p-3"><span class="opacity-70 block">Ищет</span><b>${escapeHtml(story.payload.looking_for || '—')}</b></div></div>`
            : '';
        storyModalContent.innerHTML = `<div class="text-6xl mb-auto pt-8">${escapeHtml(story.emoji)}</div><div class="text-xs font-extrabold tracking-[0.14em] uppercase text-white/70">${escapeHtml(story.eyebrow)}</div><h2 class="text-3xl font-extrabold leading-tight mt-3">${escapeHtml(story.title)}</h2><p class="mt-4 text-white/85 leading-relaxed">${escapeHtml(story.body)}</p>${collabDetails}<div class="text-xs text-white/60 mt-4">${escapeHtml(story.author_name)}</div>${cta}<div id="storyResponseArea"></div>`;
        startStoryProgress();
        if (!story.viewed) {
            story.viewed = true;
            api.markStoryViewed(story.story_id).catch(() => {});
            renderStories();
        }
    }

    function startStoryProgress() {
        window.clearInterval(progressTimer);
        let progress = 0;
        const bar = storyProgress.querySelector(`[data-story-progress="${storyIndex}"]`);
        progressTimer = window.setInterval(() => {
            progress += 2;
            if (bar) bar.style.width = `${progress}%`;
            if (progress >= 100) nextStory();
        }, 140);
    }

    function openStory(index) {
        storyIndex = index;
        storyModal.classList.add('active');
        storyModal.setAttribute('aria-hidden', 'false');
        document.body.style.overflow = 'hidden';
        renderStoryModal();
    }

    function closeStory() {
        window.clearInterval(progressTimer);
        storyModal.classList.remove('active');
        storyModal.setAttribute('aria-hidden', 'true');
        document.body.style.overflow = '';
    }

    function nextStory() {
        window.clearInterval(progressTimer);
        if (storyIndex >= stories.length - 1) return closeStory();
        storyIndex += 1;
        renderStoryModal();
    }

    function previousStory() {
        window.clearInterval(progressTimer);
        storyIndex = Math.max(0, storyIndex - 1);
        renderStoryModal();
    }

    function handleStoryAction(action) {
        const story = stories[storyIndex];
        window.clearInterval(progressTimer);
        if (action === 'OPEN_ASSISTANT') {
            const params = new URLSearchParams();
            if (story.payload.prompt) params.set('prompt', story.payload.prompt);
            window.location.href = `alfa-assistant.html${params.toString() ? `?${params}` : ''}`;
        } else if (action === 'OPEN_EXPERIMENT') {
            window.location.href = `alfa-assistant.html?experiment=${encodeURIComponent(story.payload.experiment_id)}`;
        } else if (action === 'RESPOND_COLLAB') {
            const area = document.getElementById('storyResponseArea');
            area.innerHTML = `<form id="storyResponseForm" class="mt-4 relative z-20"><textarea required minlength="3" placeholder="Напишите, чем интересна коллаборация…" class="w-full rounded-xl bg-white/95 text-gray-900 p-3 text-sm"></textarea><button class="mt-2 w-full rounded-xl bg-gray-900 text-white p-3 font-bold">Отправить отклик</button><div data-response-error class="text-xs text-white mt-2"></div></form>`;
            area.querySelector('form').addEventListener('submit', async (event) => {
                event.preventDefault();
                const form = event.currentTarget;
                const button = form.querySelector('button');
                button.disabled = true;
                try {
                    await api.respondToCollaboration(story.story_id, form.querySelector('textarea').value.trim());
                    story.responded = true;
                    renderStoryModal();
                } catch (error) {
                    form.querySelector('[data-response-error]').textContent = error.message;
                    button.disabled = false;
                }
            });
        }
    }

    function openCollaborationModal() {
        collaborationError.textContent = '';
        collaborationModal.classList.add('active');
        collaborationModal.setAttribute('aria-hidden', 'false');
        document.body.style.overflow = 'hidden';
    }

    function closeCollaborationModal() {
        collaborationModal.classList.remove('active');
        collaborationModal.setAttribute('aria-hidden', 'true');
        document.body.style.overflow = '';
    }

    async function submitCollaboration(event) {
        event.preventDefault();
        if (!collaborationForm.checkValidity()) return collaborationForm.reportValidity();
        const data = new FormData(collaborationForm);
        const submit = collaborationForm.querySelector('[type="submit"]');
        submit.disabled = true;
        try {
            await api.createCollaborationStory({
                title: data.get('title'),
                body: data.get('body'),
                offer: data.get('offer'),
                looking_for: data.get('looking_for'),
                target_kinds: data.getAll('target_kinds'),
            });
            collaborationForm.reset();
            closeCollaborationModal();
            filterCollaborations = true;
            collaborationFilter.classList.add('bg-alfa-red', 'text-white');
            await loadStories();
        } catch (error) {
            collaborationError.textContent = error.message;
        } finally {
            submit.disabled = false;
        }
    }

    async function hydrate() {
        try {
            [workspace, , experiments] = await Promise.all([
                api.getWorkspace(),
                api.getHealth(),
                api.listExperiments().catch(() => []),
            ]);
            renderMetrics();
            renderActiveSprint();
            renderMissions();
            renderLeaderboard();
            await loadStories();
            window.setTimeout(() => startLeagueTour(false), 320);
        } catch (error) {
            if (error.status === 404) {
                api.clearBusinessId();
                window.location.replace('alfa-reg.html');
                return;
            }
            storiesStrip.innerHTML = `<div class="rounded-xl bg-red-50 p-4 text-red-700 text-sm">${escapeHtml(error.message)}</div>`;
        }
    }

    storiesStrip.addEventListener('click', (event) => {
        const button = event.target.closest('[data-story-index]');
        if (button) openStory(Number(button.dataset.storyIndex));
    });
    storyModalContent.addEventListener('click', (event) => {
        const button = event.target.closest('[data-story-action]');
        if (button) handleStoryAction(button.dataset.storyAction);
    });
    storyClose.addEventListener('click', closeStory);
    storyNext.addEventListener('click', nextStory);
    storyPrev.addEventListener('click', previousStory);
    storyModal.addEventListener('click', (event) => { if (event.target === storyModal) closeStory(); });
    collaborationSearch.addEventListener('input', () => {
        window.clearTimeout(searchTimer);
        searchTimer = window.setTimeout(loadStories, 250);
    });
    collaborationFilter.addEventListener('click', async () => {
        filterCollaborations = !filterCollaborations;
        collaborationFilter.classList.toggle('bg-alfa-red', filterCollaborations);
        collaborationFilter.classList.toggle('text-white', filterCollaborations);
        await loadStories();
    });
    createCollaboration.addEventListener('click', openCollaborationModal);
    collaborationClose.addEventListener('click', closeCollaborationModal);
    collaborationModal.addEventListener('click', (event) => { if (event.target === collaborationModal) closeCollaborationModal(); });
    collaborationForm.addEventListener('submit', submitCollaboration);
    document.getElementById('globalSearchButton').addEventListener('click', () => {
        document.getElementById('storiesSection').scrollIntoView({ behavior: 'smooth', block: 'start' });
        collaborationSearch.focus();
    });
    startTourButton.addEventListener('click', () => startLeagueTour(true));

    hydrate();
})();
