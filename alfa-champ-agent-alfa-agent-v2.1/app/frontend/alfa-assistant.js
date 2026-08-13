(function () {
    'use strict';

    const api = window.AlfaLigaApi;
    if (!api) throw new Error('AlfaLigaApi must be loaded before alfa-assistant.js');

    if (!api.hasBusinessId()) {
        window.location.replace('alfa-reg.html');
        return;
    }

    const grid = document.getElementById('slidersGrid');
    const scenarioGallery = document.getElementById('scenarioGallery');
    const modelingSummary = document.getElementById('modelingSummary');
    const searchInput = document.getElementById('parameterSearch');
    const chatInput = document.getElementById('chatInput');
    const chatMessages = document.getElementById('chatMessages');
    const chatScroll = document.getElementById('chatScroll');
    const historyList = document.getElementById('historyList');
    const sidebar = document.getElementById('historySidebar');
    const sidebarOverlay = document.getElementById('sidebarOverlay');
    const scenarioType = document.getElementById('scenarioType');
    const sendButton = document.getElementById('sendButton');
    const checkDataButton = document.getElementById('checkDataButton');
    const runModelButton = document.getElementById('runModelButton');
    const apiStatusDot = document.getElementById('apiStatusDot');
    const apiStatusText = document.getElementById('apiStatusText');
    const modal = document.getElementById('decisionModal');
    const modalTitle = document.getElementById('decisionModalTitle');
    const modalContent = document.getElementById('decisionModalContent');
    const modalClose = document.getElementById('decisionModalClose');
    const tabs = document.getElementById('decisionTabs');
    const startTourButton = document.getElementById('startTourButton');

    const sliders = new Map();
    let workspace = null;
    let currentDecision = null;
    let currentExperiment = null;
    let lastReadiness = null;
    let agentStatus = null;
    let activeTab = 'recommendation';
    let chatSessions = [newSession('Новое моделирование')];
    let activeSessionId = chatSessions[0].id;
    const tourKey = `alfaLigaProductTourV4:${api.businessId}`;

    const scenarioIcons = {
        AUTO: 'fa-wand-magic-sparkles',
        GENERATE: 'fa-layer-group',
        MORNING_DISCOUNT: 'fa-mug-hot',
        REPEAT_BONUS: 'fa-rotate',
        MICRO_AD_TEST: 'fa-bullhorn',
        PRICE_CHANGE: 'fa-tags',
        OPENING_HOURS_CHANGE: 'fa-clock',
        PRODUCT_BUNDLE: 'fa-box-open',
        WASTE_REDUCTION: 'fa-recycle',
        INVENTORY_REBALANCE: 'fa-boxes-stacked',
        NO_SHOW_PREVENTION: 'fa-calendar-check',
        NO_ACTION: 'fa-shield-halved',
    };

    function escapeHtml(value) {
        return String(value ?? '')
            .replaceAll('&', '&amp;')
            .replaceAll('<', '&lt;')
            .replaceAll('>', '&gt;')
            .replaceAll('"', '&quot;')
            .replaceAll("'", '&#039;');
    }

    function newSession(title) {
        return {
            id: `${Date.now()}-${Math.random().toString(16).slice(2)}`,
            title,
            date: 'Только что',
            messages: [{
                sender: 'ai',
                text: 'Опишите управленческое решение. Я проверю данные, выберу один лучший сценарий и соберу понятный план эксперимента.',
            }],
        };
    }

    function activeSession() {
        return chatSessions.find((session) => session.id === activeSessionId);
    }

    function setApiStatus(status, text) {
        apiStatusText.textContent = text;
        apiStatusDot.className = 'w-2 h-2 rounded-full inline-block';
        if (status === 'ready') apiStatusDot.classList.add('bg-green-500');
        else if (status === 'error') apiStatusDot.classList.add('bg-red-500');
        else apiStatusDot.classList.add('bg-amber-400', 'animate-pulse');
    }

    function formatNumber(value, format, unit = '') {
        const number = Number(value || 0);
        if (format === 'money' || format === 'currency') {
            return `${Math.round(number).toLocaleString('ru-RU')} ₽`;
        }
        if (format === 'percent') return `${(number * 100).toLocaleString('ru-RU', { maximumFractionDigits: 1 })}%`;
        if (format === 'signed') return `${number > 0 ? '+' : ''}${number.toLocaleString('ru-RU')} ${unit}`.trim();
        if (format === 'ratio') return `${number.toLocaleString('ru-RU', { maximumFractionDigits: 1 })}×`;
        return `${number.toLocaleString('ru-RU', { maximumFractionDigits: 1 })}${unit ? ` ${unit}` : ''}`;
    }

    function renderScenarioOptions() {
        scenarioType.innerHTML = workspace.scenarios
            .map((scenario) => `<option value="${escapeHtml(scenario.scenario_id)}">${escapeHtml(scenario.label)}</option>`)
            .join('');
        renderScenarioGallery();
    }

    function renderScenarioGallery() {
        scenarioGallery.innerHTML = workspace.scenarios.map((scenario) => `
            <button type="button" data-scenario-id="${escapeHtml(scenario.scenario_id)}" class="scenario-card w-[148px] min-h-[82px] shrink-0 rounded-2xl border border-gray-200 bg-white p-3 text-left hover:border-red-200 hover:shadow-sm transition">
                <div class="flex items-center justify-between"><span class="w-8 h-8 rounded-xl bg-gray-100 text-gray-500 flex items-center justify-center"><i class="fa-solid ${scenarioIcons[scenario.scenario_id] || 'fa-flask'} text-xs"></i></span><i class="fa-solid fa-circle-check text-alfa-red opacity-0" data-selected-icon></i></div>
                <b class="block text-[11px] leading-[15px] mt-2">${escapeHtml(scenario.label)}</b>
            </button>`).join('');
        updateScenarioCards();
    }

    function updateScenarioCards() {
        scenarioGallery.querySelectorAll('[data-scenario-id]').forEach((card) => {
            const active = card.dataset.scenarioId === scenarioType.value;
            card.classList.toggle('border-alfa-red', active);
            card.classList.toggle('bg-alfa-lightRed', active);
            card.classList.toggle('border-gray-200', !active);
            card.querySelector('[data-selected-icon]').classList.toggle('opacity-0', !active);
        });
    }

    function sliderHtml(parameter) {
        return `
            <div class="flex justify-between items-start gap-3">
                <div class="min-w-0">
                    <label class="font-semibold text-gray-800 text-sm" for="${escapeHtml(parameter.parameter_id)}">${escapeHtml(parameter.label)}</label>
                    <div class="text-[11px] text-gray-500 mt-0.5">${escapeHtml(parameter.aliases.join(' · '))}</div>
                </div>
                <span class="font-extrabold text-alfa-dark text-lg whitespace-nowrap" data-slider-value></span>
            </div>
            <input type="range" id="${escapeHtml(parameter.parameter_id)}" min="${parameter.minimum}" max="${parameter.maximum}" step="${parameter.step}" value="${parameter.default}" class="w-full cursor-pointer mt-2">
            <div class="flex justify-between text-[10px] text-gray-400 font-medium">
                <span>${formatNumber(parameter.minimum, parameter.format, parameter.unit)}</span>
                <span>${formatNumber(parameter.maximum, parameter.format, parameter.unit)}</span>
            </div>
        `;
    }

    function renderMetricCards() {
        return `<div class="grid grid-cols-1 md:grid-cols-3 gap-3">${workspace.metrics.map((metric) => `
            <article class="rounded-xl bg-white border border-gray-100 p-3" data-search-text="${escapeHtml(`${metric.label} ${metric.description}`.toLowerCase())}">
                <div class="text-[11px] font-bold uppercase tracking-wide text-gray-400">${escapeHtml(metric.label)}</div>
                <div class="text-lg font-extrabold mt-1">${formatNumber(metric.value, metric.format, metric.unit)}</div>
                <div class="text-[11px] text-gray-500 mt-1">${escapeHtml(metric.description)}</div>
                <div class="text-[10px] text-green-600 font-bold mt-2">${escapeHtml(metric.source)} · ${Math.round(metric.confidence * 100)}%</div>
            </article>`).join('')}</div>`;
    }

    function renderParameterGroups() {
        sliders.clear();
        grid.innerHTML = '';
        workspace.parameter_groups.forEach((group) => {
            const section = document.createElement('details');
            section.dataset.groupId = group.group_id;
            section.className = 'rounded-2xl border border-gray-100 bg-gray-50/50 overflow-hidden';
            section.open = !group.collapsed_by_default;
            const parameters = workspace.parameters.filter((item) => item.group === group.group_id);
            section.innerHTML = `
                <summary class="cursor-pointer list-none p-4 flex items-center justify-between gap-4 bg-white hover:bg-gray-50 transition">
                    <span><b class="text-gray-900">${escapeHtml(group.title)}</b><span class="block text-xs text-gray-500 mt-0.5">${escapeHtml(group.description)}</span></span>
                    <i class="fa-solid fa-chevron-down text-gray-400 text-xs"></i>
                </summary>
                <div class="p-4 ${group.group_id === 'live' ? '' : 'grid grid-cols-1 md:grid-cols-2 gap-4'}" data-group-body></div>`;
            const body = section.querySelector('[data-group-body]');
            if (group.group_id === 'live') {
                body.innerHTML = renderMetricCards();
            } else {
                parameters.forEach((parameter) => {
                    const wrapper = document.createElement('article');
                    wrapper.className = 'rounded-xl border border-transparent bg-white p-3 hover:border-gray-200 transition';
                    wrapper.dataset.parameterId = parameter.parameter_id;
                    wrapper.dataset.parameterKind = parameter.group;
                    wrapper.dataset.searchText = `${parameter.label} ${parameter.aliases.join(' ')}`.toLowerCase();
                    wrapper.innerHTML = sliderHtml(parameter);
                    body.appendChild(wrapper);
                    const input = wrapper.querySelector('input');
                    sliders.set(parameter.parameter_id, { parameter, wrapper, input, display: wrapper.querySelector('[data-slider-value]') });
                    input.addEventListener('input', () => handleSliderInput(sliders.get(parameter.parameter_id)));
                    updateSlider(sliders.get(parameter.parameter_id));
                });
            }
            grid.appendChild(section);
        });
        updateScenarioVisibility();
        renderModelingSummary();
    }

    function updateSlider(item) {
        const value = Number(item.input.value);
        const range = Number(item.input.max) - Number(item.input.min);
        const percentage = range ? ((value - Number(item.input.min)) / range) * 100 : 0;
        item.input.style.background = `linear-gradient(to right, #EF3124 0%, #EF3124 ${percentage}%, #E5E7EB ${percentage}%, #E5E7EB 100%)`;
        item.display.textContent = formatNumber(value, item.parameter.format, item.parameter.unit);
    }

    function handleSliderInput(item) {
        updateSlider(item);
        if (['test_group_pct', 'control_group_pct'].includes(item.parameter.parameter_id)) {
            const otherId = item.parameter.parameter_id === 'test_group_pct' ? 'control_group_pct' : 'test_group_pct';
            const other = sliders.get(otherId);
            if (other && parameterValue('test_group_pct') + parameterValue('control_group_pct') > 100) {
                const allowed = 100 - Number(item.input.value);
                other.input.value = Math.max(Number(other.input.min), Math.min(Number(other.input.max), allowed));
                updateSlider(other);
            }
        }
        renderModelingSummary();
    }

    function renderModelingSummary() {
        if (!workspace || !modelingSummary) return;
        const test = parameterValue('test_group_pct');
        const control = parameterValue('control_group_pct');
        const reserve = Math.max(0, 100 - test - control);
        const demand = parameterValue('demand_shift_pct');
        const costs = parameterValue('cost_shift_pct');
        const capacity = parameterValue('capacity_buffer_pct');
        const effect = parameterValue('minimum_effect_pct');
        modelingSummary.innerHTML = `
            <article class="rounded-2xl bg-[#171717] text-white p-4"><div class="text-[9px] uppercase tracking-wider text-white/45 font-extrabold">Дизайн пилота</div><b class="block mt-1 text-sm">${test}% тест · ${control}% контроль</b><div class="mt-3 h-2 rounded-full overflow-hidden flex bg-white/10"><span class="bg-alfa-red" style="width:${test}%"></span><span class="bg-purple-500" style="width:${control}%"></span><span class="bg-white/20" style="width:${reserve}%"></span></div><div class="text-[10px] text-white/45 mt-2">Резерв аудитории: ${reserve}%</div></article>
            <article class="rounded-2xl bg-orange-50 border border-orange-100 p-4"><div class="text-[9px] uppercase tracking-wider text-orange-500 font-extrabold">Стресс рынка</div><b class="block mt-1 text-sm">Спрос ${demand > 0 ? '+' : ''}${demand}%</b><div class="text-xs text-gray-500 mt-2">Себестоимость ${costs > 0 ? '+' : ''}${costs}%</div></article>
            <article class="rounded-2xl bg-green-50 border border-green-100 p-4"><div class="text-[9px] uppercase tracking-wider text-green-600 font-extrabold">Порог безопасности</div><b class="block mt-1 text-sm">Эффект ≥ ${effect}%</b><div class="text-xs text-gray-500 mt-2">Резерв мощности ${capacity}%</div></article>`;
    }

    function parameterValue(id) {
        const item = sliders.get(id);
        return item ? Number(item.input.value) : 0;
    }

    function updateScenarioVisibility() {
        if (!workspace) return;
        const selected = scenarioType.value;
        const scenario = workspace.scenarios.find((item) => item.scenario_id === selected);
        const relevant = new Set(scenario ? scenario.field_ids : []);
        sliders.forEach((item) => {
            if (item.parameter.group !== 'action') return;
            const show = ['AUTO', 'GENERATE'].includes(selected) || relevant.has(item.parameter.parameter_id);
            item.wrapper.hidden = !show;
        });
        const actionSection = grid.querySelector('[data-group-id="action"]');
        const hasVisibleAction = [...sliders.values()].some((item) => item.parameter.group === 'action' && !item.wrapper.hidden);
        if (actionSection) actionSection.hidden = !hasVisibleAction;
        updateScenarioCards();
        renderModelingSummary();
    }

    function filterParameters() {
        const needle = searchInput.value.trim().toLowerCase();
        grid.querySelectorAll('[data-search-text]').forEach((element) => {
            element.hidden = Boolean(needle) && !element.dataset.searchText.includes(needle);
            if (needle && !element.hidden) element.closest('details').open = true;
        });
        grid.querySelectorAll('details').forEach((section) => {
            const searchable = [...section.querySelectorAll('[data-search-text]')];
            section.hidden = Boolean(needle) && searchable.length > 0 && searchable.every((item) => item.hidden);
        });
        if (!needle) updateScenarioVisibility();
    }

    function resetSliders() {
        sliders.forEach((item) => {
            item.input.value = item.parameter.default;
            updateSlider(item);
        });
        renderModelingSummary();
    }

    function inferScenario(text) {
        const normalized = text.toLowerCase().replaceAll('ё', 'е');
        if (normalized.includes('ничего не') || normalized.includes('без изменений')) return 'NO_ACTION';
        if (normalized.includes('списан') || normalized.includes('отход')) return 'WASTE_REDUCTION';
        if (normalized.includes('залеж') || normalized.includes('оборачиваем')) return 'INVENTORY_REBALANCE';
        if (normalized.includes('неяв') || normalized.includes('не приш')) return 'NO_SHOW_PREVENTION';
        if (normalized.includes('бонус') || normalized.includes('повторн')) return 'REPEAT_BONUS';
        if (normalized.includes('реклам') || normalized.includes('трафик')) return 'MICRO_AD_TEST';
        if (['набор', 'комбо', 'комплект', 'комплекс'].some((word) => normalized.includes(word))) return 'PRODUCT_BUNDLE';
        if (normalized.includes('график') || normalized.includes('часы') || normalized.includes('окна')) return 'OPENING_HOURS_CHANGE';
        if (normalized.includes('цен')) return 'PRICE_CHANGE';
        if (normalized.includes('скид')) return 'MORNING_DISCOUNT';
        return 'GENERATE';
    }

    function scenarioRequest(scenarioId, userText) {
        const duration = parameterValue('duration_days');
        const budget = parameterValue('action_budget');
        const goal = userText ? ` Цель: ${userText}` : '';
        const templates = {
            MORNING_DISCOUNT: `Дать скидку ${parameterValue('discount_pct')}% в слабые часы на ${duration} дней с бюджетом ${budget} рублей.`,
            REPEAT_BONUS: `Дать бонус ${parameterValue('bonus_pct')}% за повторное действие на ${duration} дней с бюджетом ${budget} рублей.`,
            MICRO_AD_TEST: `Запустить рекламу с бюджетом ${budget} рублей на ${duration} дней.`,
            PRICE_CHANGE: `Изменить цену на ${parameterValue('price_change_pct')}% на ${duration} дней с бюджетом ${budget} рублей.`,
            OPENING_HOURS_CHANGE: `Изменить часы работы: открытие ${parameterValue('opening_hour')}:00, закрытие ${parameterValue('closing_hour')}:00 на ${duration} дней с бюджетом ${budget} рублей.`,
            PRODUCT_BUNDLE: `Запустить комплект, комбо или комплекс со скидкой ${parameterValue('bundle_discount_pct')}% на ${duration} дней с бюджетом ${budget} рублей.`,
            WASTE_REDUCTION: `Снизить производство тестовых позиций на ${parameterValue('production_reduction_pct')}% на ${duration} дней с бюджетом ${budget} рублей.`,
            INVENTORY_REBALANCE: `Проверить механику для остатков старше ${parameterValue('stock_age_days')} дней со скидкой ${parameterValue('inventory_discount_pct')}% на ${duration} дней с бюджетом ${budget} рублей.`,
            NO_SHOW_PREVENTION: `Напоминать за ${parameterValue('reminder_hours')} часов и проверить предоплату ${parameterValue('prepayment_pct')}% на ${duration} дней с бюджетом ${budget} рублей.`,
            NO_ACTION: 'Пока ничего не менять и сохранить текущую стратегию.',
        };
        return `${templates[scenarioId] || userText}${goal}`.trim();
    }

    function buildDecisionPayload(text) {
        const selected = scenarioType.value;
        const resolved = selected === 'AUTO' ? inferScenario(text) : selected;
        return {
            business_id: api.businessId,
            mode: resolved === 'GENERATE' ? 'GENERATE' : 'EVALUATE',
            request: scenarioRequest(resolved, text),
            overrides: {
                max_budget: parameterValue('max_budget'),
                max_loss: parameterValue('max_loss'),
                min_cash_reserve: parameterValue('min_cash_reserve'),
            },
            modeling_assumptions: {
                test_group_pct: parameterValue('test_group_pct'),
                control_group_pct: parameterValue('control_group_pct'),
                minimum_effect_pct: parameterValue('minimum_effect_pct'),
                demand_shift_pct: parameterValue('demand_shift_pct'),
                cost_shift_pct: parameterValue('cost_shift_pct'),
                capacity_buffer_pct: parameterValue('capacity_buffer_pct'),
            },
            conversation_context: activeSession().messages
                .slice(0, -1)
                .filter((item) => ['user', 'ai'].includes(item.sender))
                .map((item) => ({
                    role: item.sender === 'user' ? 'user' : 'assistant',
                    content: item.contextText || item.text || '',
                }))
                .filter((item) => item.content)
                .slice(-6),
            seed: 42,
        };
    }

    function readTourState() {
        try {
            return JSON.parse(window.localStorage.getItem(tourKey)) || { phase: 'assistant' };
        } catch (_) {
            return { phase: 'assistant' };
        }
    }

    function writeTourPhase(phase) {
        window.localStorage.setItem(tourKey, JSON.stringify({ phase }));
    }

    function startAssistantTour(force = false) {
        if (!window.AlfaTour || !workspace) return;
        const state = readTourState();
        if (force || state.phase === 'league') writeTourPhase('assistant');
        if (readTourState().phase !== 'assistant') return;
        const assumptions = grid.querySelector('[data-group-id="assumptions"]');
        if (assumptions) assumptions.open = true;
        window.AlfaTour.start({
            steps: [
                { target: '#scenarioGallery', title: 'Сначала выберите механику', text: 'Карточки уже отфильтрованы под HORECA, e-commerce или beauty. Нерелевантные отраслевые сценарии сюда не попадут.', action: 'click', actionLabel: 'Нажмите любую механику' },
                { target: '[data-group-id="assumptions"]', title: 'Соберите честный стресс-тест', text: 'Доля теста, контроль, минимальный эффект, спрос, себестоимость и запас мощности действительно меняют Monte Carlo, а не только интерфейс.', action: 'input', actionLabel: 'Передвиньте любой ползунок' },
                { target: '#runModelButton', title: 'Запустите расчёт', text: 'AI проверит hard rules, выполнит 5 000 прогонов и покажет рекомендацию вместе с риском P10/P50/P90.', action: 'click', actionLabel: 'Нажмите «Смоделировать»', onAction: () => writeTourPhase('result') },
            ],
        });
    }

    function startResultTour() {
        if (!window.AlfaTour || readTourState().phase !== 'result') return;
        window.setTimeout(() => {
            window.AlfaTour.start({
                steps: [{ target: '#decisionModalPanel', title: 'Из прогноза — в исполнимый спринт', text: 'Проверьте рекомендацию, план, паспорт A/B-теста и расчёт. Кнопка «Принять спринт» сохранит его в backend и добавит живую карточку на главный экран.', buttonLabel: 'Завершить обучение' }],
                onFinish: () => writeTourPhase('done'),
            });
        }, 240);
    }

    function renderMessages() {
        chatMessages.innerHTML = '';
        activeSession().messages.forEach((message) => {
            const isUser = message.sender === 'user';
            const wrapper = document.createElement('div');
            wrapper.className = `flex gap-3 max-w-[96%] chat-message ${isUser ? 'self-end flex-row-reverse' : 'self-start'}`;
            const avatar = document.createElement('div');
            avatar.className = isUser
                ? 'w-8 h-8 rounded-full bg-alfa-lightRed flex items-center justify-center text-sm shrink-0 mt-1 border border-red-100'
                : 'w-8 h-8 rounded-full bg-[#FFD6D6] flex items-center justify-center text-sm shrink-0 mt-1';
            avatar.textContent = isUser ? 'А' : '🤖';
            const bubble = document.createElement('div');
            bubble.className = isUser
                ? 'bg-alfa-red text-white p-3 md:p-4 rounded-2xl rounded-tr-sm shadow-md'
                : `bg-white p-3 md:p-4 rounded-2xl rounded-tl-sm shadow-sm border w-full overflow-hidden ${message.sender === 'error' ? 'border-red-200 text-red-700' : 'border-gray-100'}`;
            if (message.html) bubble.innerHTML = message.html;
            else {
                const paragraph = document.createElement('p');
                paragraph.className = `text-sm ${message.sender === 'system' ? 'text-gray-500 italic' : ''}`;
                paragraph.textContent = message.text;
                bubble.appendChild(paragraph);
            }
            wrapper.append(avatar, bubble);
            chatMessages.appendChild(wrapper);
        });
        chatScroll.scrollTo({ top: chatScroll.scrollHeight, behavior: 'smooth' });
    }

    function decisionSummaryHtml(decision) {
        const readiness = decision.readiness;
        const recommendation = decision.recommendation;
        if (!recommendation) {
            const question = decision.clarifying_question
                ? `<div class="mt-3 rounded-lg bg-amber-50 p-3 text-amber-900"><b>Уточните:</b> ${escapeHtml(decision.clarifying_question)}</div>`
                : '';
            return `<div class="text-sm"><b>Безопасное решение пока не найдено.</b><p class="text-gray-600 mt-2">${escapeHtml(readiness.summary)}</p>${question}<button data-action="open-decision" data-tab="recommendation" class="mt-3 px-3 py-2 rounded-lg bg-alfa-red text-white text-xs font-bold">Посмотреть, какие данные нужны</button></div>`;
        }
        return `<div class="text-sm">
            <div class="text-[10px] font-extrabold tracking-wide text-green-700 uppercase">${escapeHtml(readiness.status === 'BLOCKED' ? 'Нужны данные' : 'Рекомендация готова')}</div>
            <b class="block mt-1">${escapeHtml(recommendation.headline)}</b>
            <p class="text-gray-600 mt-2">${escapeHtml(recommendation.executive_summary)}</p>
            <div class="grid grid-cols-2 gap-2 mt-3 text-xs">
                <div class="rounded-lg bg-gray-50 p-2"><span class="text-gray-400 block">Шанс KPI</span><b>${api.formatPercent(recommendation.success_probability)}</b></div>
                <div class="rounded-lg bg-gray-50 p-2"><span class="text-gray-400 block">Эффект прибыли</span><b>${api.formatCurrency(recommendation.expected_effect)}</b></div>
            </div>
            <button data-action="open-decision" data-tab="recommendation" class="mt-3 w-full px-3 py-2.5 rounded-lg bg-alfa-red text-white text-xs font-bold hover:bg-red-600">Открыть решение и план</button>
        </div>`;
    }

    async function sendDataToAI() {
        let text = chatInput.value.trim();
        if (!text) {
            const scenario = workspace.scenarios.find((item) => item.scenario_id === scenarioType.value);
            text = scenario ? scenario.suggested_prompt : '';
        }
        if (!text || sendButton.disabled) return;
        const session = activeSession();
        if (session.messages.length <= 1) {
            session.title = text.length > 28 ? `${text.slice(0, 28)}…` : text;
            updateHistoryUI();
        }
        session.messages.push({ sender: 'user', text });
        session.messages.push({ sender: 'system', text: 'Проверяю качество данных, извлекаю отраслевые кейсы, обновляю Bayesian posterior и запускаю 5 000 Monte Carlo-прогонов…' });
        chatInput.value = '';
        sendButton.disabled = true;
        chatInput.disabled = true;
        renderMessages();
        try {
            currentDecision = await api.createDecision(buildDecisionPayload(text));
            lastReadiness = currentDecision.readiness;
            currentExperiment = null;
            session.messages.pop();
            session.messages.push({
                sender: 'ai',
                html: decisionSummaryHtml(currentDecision),
                contextText: currentDecision.clarifying_question
                    || (currentDecision.recommendation && currentDecision.recommendation.executive_summary)
                    || 'Безопасное решение пока не найдено.',
            });
            setApiStatus('ready', 'Решение и план готовы');
            openDecision('recommendation');
            startResultTour();
        } catch (error) {
            session.messages.pop();
            session.messages.push({ sender: 'error', text: error.message });
            setApiStatus('error', 'Ошибка моделирования');
            if (readTourState().phase === 'result') {
                writeTourPhase('assistant');
                window.setTimeout(() => startAssistantTour(false), 350);
            }
        } finally {
            sendButton.disabled = false;
            chatInput.disabled = false;
            renderMessages();
        }
    }

    function readinessHtml(readiness) {
        const colors = {
            READY: 'bg-green-50 border-green-200 text-green-900',
            LIMITED: 'bg-amber-50 border-amber-200 text-amber-900',
            BLOCKED: 'bg-red-50 border-red-200 text-red-900',
        };
        return `<section class="rounded-2xl border p-4 ${colors[readiness.status]}">
            <div class="flex flex-wrap items-center justify-between gap-2"><b>Готовность данных: ${escapeHtml(readiness.status)}</b><span class="text-sm font-bold">${Math.round(readiness.coverage * 100)}% · ${escapeHtml(readiness.window_label)}</span></div>
            <p class="text-sm mt-2">${escapeHtml(readiness.summary)}</p>
            <details class="mt-3 text-xs"><summary class="cursor-pointer font-bold">Что проверено</summary><div class="grid md:grid-cols-2 gap-2 mt-2">${readiness.checks.map((check) => `<div class="rounded-lg bg-white/70 p-2"><b>${escapeHtml(check.label)}</b> · ${escapeHtml(check.status)}<br><span class="opacity-70">${escapeHtml(check.explanation)}</span></div>`).join('')}</div></details>
        </section>`;
    }

    function recommendationTabHtml() {
        const decision = currentDecision;
        if (!decision) {
            return lastReadiness
                ? `${readinessHtml(lastReadiness)}${readinessTasksHtml(lastReadiness)}<div class="mt-4"><button data-action="close-and-model" class="px-5 py-3 bg-alfa-red text-white rounded-xl font-bold">Перейти к моделированию</button></div>`
                : emptyState('Сначала проверьте данные или отправьте задачу в чат.');
        }
        const rec = decision.recommendation;
        const dataTasks = readinessTasksHtml(decision.readiness);
        if (!rec) {
            const question = decision.clarifying_question
                ? `<div class="mt-4 rounded-2xl bg-amber-50 border border-amber-200 p-4 text-amber-900"><b>Агенту нужно одно уточнение</b><p class="mt-2">${escapeHtml(decision.clarifying_question)}</p></div>`
                : '';
            return `${readinessHtml(decision.readiness)}${question}${dataTasks}${blockedHtml(decision)}`;
        }
        const alternatives = decision.best_candidates.slice(1);
        return `${readinessHtml(decision.readiness)}
            <section class="mt-5 rounded-[24px] bg-white border border-gray-100 shadow-soft p-5 md:p-7">
                <div class="text-xs font-extrabold tracking-wider uppercase text-alfa-red">${rec.recommendation_type === 'LEARNING_TEST' ? 'Обучающий тест' : 'Основное решение'}</div>
                <h3 class="text-2xl md:text-3xl font-extrabold mt-2">${escapeHtml(rec.headline)}</h3>
                <p class="text-gray-600 mt-3 max-w-3xl">${escapeHtml(rec.executive_summary)}</p>
                <div class="grid grid-cols-2 lg:grid-cols-4 gap-3 mt-5">
                    ${statCard('Вероятность успеха', api.formatPercent(rec.success_probability), 'fa-chart-line')}
                    ${statCard('Маржинальная прибыль', api.formatCurrency(rec.expected_effect), 'fa-coins')}
                    ${statCard('Бюджет', api.formatCurrency(rec.budget), 'fa-wallet')}
                    ${statCard('Срок', `${rec.duration_days} дней`, 'fa-calendar-days')}
                </div>
                <div class="grid lg:grid-cols-2 gap-5 mt-6">
                    <div><b>Почему именно это</b><ul class="mt-3 space-y-2 text-sm text-gray-700">${rec.why_this_option.map((item) => `<li class="flex gap-2"><i class="fa-solid fa-check text-green-500 mt-1"></i><span>${escapeHtml(item)}</span></li>`).join('')}</ul></div>
                    <div class="rounded-2xl bg-purple-50 p-4"><div class="text-xs uppercase tracking-wide text-purple-600 font-extrabold">Критерий успеха</div><b class="block mt-2">${escapeHtml(rec.protocol.success_criterion)}</b><p class="text-sm text-purple-900/70 mt-2">Окупаемость: ${escapeHtml(rec.payback_label)}. CVaR10: ${api.formatCurrency(rec.cvar10_loss)}.</p>${rec.next_step ? `<p class="text-sm font-bold mt-3">Дальше: ${escapeHtml(rec.next_step)}</p>` : ''}</div>
                </div>
                <div class="flex flex-wrap gap-3 mt-6"><button data-action="prepare-experiment" class="px-5 py-3 bg-alfa-red text-white rounded-xl font-bold hover:bg-red-600"><i class="fa-solid fa-flag-checkered mr-2"></i>Принять спринт</button><button data-action="show-tab" data-tab="plan" class="px-5 py-3 bg-gray-100 text-gray-800 rounded-xl font-bold hover:bg-gray-200">Посмотреть план</button></div>
                ${alternatives.length ? `<details class="mt-6 border-t border-gray-100 pt-4"><summary class="cursor-pointer font-bold text-gray-700">Другие варианты (${alternatives.length})</summary><div class="grid md:grid-cols-2 gap-3 mt-3">${alternatives.map((card) => `<article class="rounded-xl bg-gray-50 p-4"><b>${escapeHtml(card.name)}</b><div class="text-xs text-gray-500 mt-2">${card.duration_days} дней · ${api.formatCurrency(card.budget)}</div><div class="text-sm mt-2">Шанс ${api.formatPercent(card.kpi_success_probability)} · эффект ${api.formatCurrency(card.expected_financial_effect)}</div></article>`).join('')}</div></details>` : ''}
            </section>${dataTasks}${blockedHtml(decision)}`;
    }

    function readinessTasksHtml(readiness) {
        return readiness.required_actions.length
            ? `<div class="mt-4 rounded-2xl bg-white border border-gray-100 p-4"><b>Что улучшить в данных</b><ul class="mt-2 space-y-2 text-sm">${readiness.required_actions.map((task) => `<li class="flex gap-2"><span>•</span><span><b>${escapeHtml(task.title)}</b><br><span class="text-gray-500">${escapeHtml(task.instruction)}</span></span></li>`).join('')}</ul></div>`
            : '<div class="mt-4 rounded-2xl bg-green-50 border border-green-100 p-4 text-sm text-green-800"><b>Обязательных пробелов нет.</b> Можно переходить к моделированию.</div>';
    }

    function planTabHtml() {
        const rec = currentDecision && currentDecision.recommendation;
        if (!rec) return emptyState('План появится после безопасной рекомендации.');
        return `<section class="max-w-4xl mx-auto">
            <div class="rounded-2xl bg-white border border-gray-100 p-5"><div class="text-xs font-extrabold uppercase tracking-wide text-alfa-red">Готовый маршрут</div><h3 class="text-2xl font-extrabold mt-2">Что, когда и кто делает</h3><p class="text-gray-500 text-sm mt-2">Стоимость шагов не превысит общий бюджет ${api.formatCurrency(rec.budget)}.</p></div>
            <div class="mt-4 space-y-3">${rec.action_plan.map((step, index) => `<article class="rounded-2xl bg-white border border-gray-100 p-4 flex gap-4"><div class="w-10 h-10 rounded-full bg-alfa-lightRed text-alfa-red font-extrabold flex items-center justify-center shrink-0">${index + 1}</div><div class="flex-1"><div class="flex flex-wrap justify-between gap-2"><b>${escapeHtml(step.title)}</b><span class="text-xs font-bold text-gray-400">День ${step.due_day} · ${escapeHtml(step.responsible)}</span></div><p class="text-sm text-gray-600 mt-2">${escapeHtml(step.instruction)}</p><div class="text-xs text-gray-400 mt-2">Оценка затрат: ${api.formatCurrency(step.estimated_cost)}</div></div></article>`).join('')}</div>
            <button data-action="prepare-experiment" class="mt-5 px-5 py-3 bg-alfa-red text-white rounded-xl font-bold"><i class="fa-solid fa-flag-checkered mr-2"></i>Принять спринт</button>
        </section>`;
    }

    function protocolHtml(protocol) {
        return `<section class="rounded-2xl bg-white border border-gray-100 p-5">
            <div class="flex flex-wrap items-center justify-between gap-2"><h3 class="text-xl font-extrabold">Паспорт теста</h3><span class="px-3 py-1 rounded-full bg-purple-50 text-purple-700 text-xs font-bold">${protocol.duration_days} дней · ${api.formatCurrency(protocol.budget)}</span></div>
            <div class="grid md:grid-cols-2 gap-4 mt-4 text-sm">
                <div><span class="text-gray-400 text-xs block">Гипотеза</span><b>${escapeHtml(protocol.hypothesis)}</b></div>
                <div><span class="text-gray-400 text-xs block">Главная метрика</span><b>${escapeHtml(protocol.primary_metric_label)}</b> · baseline ${escapeHtml(protocol.baseline_display)}</div>
                <div><span class="text-gray-400 text-xs block">Тестовая группа</span>${escapeHtml(protocol.test_group)}</div>
                <div><span class="text-gray-400 text-xs block">Контрольная группа</span>${escapeHtml(protocol.control_group)}</div>
            </div>
            <div class="mt-4 rounded-xl bg-green-50 p-3 text-sm text-green-900"><b>Успех:</b> ${escapeHtml(protocol.success_criterion)}</div>
            <details class="mt-3 text-sm"><summary class="cursor-pointer font-bold">Stop-loss и guardrails</summary><ul class="mt-2 list-disc pl-5 text-gray-600">${[...protocol.stop_conditions, ...protocol.guardrails].map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul></details>
        </section>`;
    }

    function experimentTabHtml() {
        const rec = currentDecision && currentDecision.recommendation;
        if (!currentExperiment) {
            if (!rec) return emptyState('Сначала получите рекомендацию.');
            return `${protocolHtml(rec.protocol)}<section class="mt-4 rounded-2xl bg-white border border-gray-100 p-5"><h3 class="text-lg font-bold">Следующий шаг</h3><p class="text-sm text-gray-600 mt-2">Принятие добавит спринт на главный экран, но ничего не запустит без вашего отдельного подтверждения. Сначала будет чек-лист подготовки.</p><button data-action="prepare-experiment" class="mt-4 px-5 py-3 bg-alfa-red text-white rounded-xl font-bold"><i class="fa-solid fa-flag-checkered mr-2"></i>Принять и добавить в Лигу</button></section>`;
        }
        const experiment = currentExperiment;
        const required = experiment.execution_plan.filter((task) => task.required);
        const done = required.filter((task) => task.status === 'DONE').length;
        const canLaunch = experiment.status === 'READY';
        return `${sprintHeroHtml(experiment)}${statusStepper(experiment.status)}${protocolHtml(experiment.protocol)}
            <section class="mt-4 rounded-2xl bg-white border border-gray-100 p-5">
                <div class="flex flex-wrap items-center justify-between gap-2"><h3 class="text-xl font-extrabold">Чек-лист подготовки</h3><span class="text-sm font-bold ${canLaunch ? 'text-green-600' : 'text-gray-400'}">${done} / ${required.length} обязательных</span></div>
                <div class="mt-4 space-y-2">${experiment.execution_plan.map((task) => { const disabled = ['COMPLETED', 'STOPPED'].includes(experiment.status) || (experiment.status === 'RUNNING' && task.required); return `<label class="flex gap-3 rounded-xl border ${task.status === 'DONE' ? 'border-green-200 bg-green-50' : 'border-gray-100 bg-gray-50'} p-3 ${disabled ? 'opacity-80' : 'cursor-pointer'}"><input type="checkbox" data-action="task-toggle" data-task-id="${escapeHtml(task.task_id)}" ${task.status === 'DONE' ? 'checked' : ''} ${disabled ? 'disabled' : ''} class="mt-1 accent-red-600"><span><b>${escapeHtml(task.title)}</b>${task.required ? '<span class="ml-2 text-[10px] text-alfa-red font-extrabold">ДО ЗАПУСКА</span>' : ''}<span class="block text-sm text-gray-600 mt-1">${escapeHtml(task.instruction)}</span><span class="block text-xs text-gray-400 mt-1">${escapeHtml(task.responsible)} · день ${task.due_day}</span></span></label>`; }).join('')}</div>
                ${canLaunch ? '<button data-action="launch-experiment" class="mt-5 px-5 py-3 bg-green-600 text-white rounded-xl font-bold hover:bg-green-700">Подтвердить реальный запуск</button>' : ''}
                ${experiment.status === 'RUNNING' ? '<button data-action="show-tab" data-tab="results" class="mt-5 px-5 py-3 bg-alfa-red text-white rounded-xl font-bold">Внести фактический результат</button>' : ''}
                ${['COMPLETED', 'STOPPED'].includes(experiment.status) ? '<button data-action="show-tab" data-tab="results" class="mt-5 px-5 py-3 bg-alfa-red text-white rounded-xl font-bold">Открыть итог</button>' : ''}
            </section>
            <details class="mt-4 rounded-2xl bg-white border border-gray-100 p-4 text-sm"><summary class="cursor-pointer font-bold">Какие сервисы подготовят действие</summary><div class="grid md:grid-cols-2 gap-2 mt-3">${experiment.product_actions.map((item) => `<div class="rounded-lg bg-gray-50 p-3"><b>${escapeHtml(item.product_name)}</b><br><span class="text-gray-500">${escapeHtml(item.action)} · ${escapeHtml(item.integration_status)}</span></div>`).join('')}</div></details>`;
    }

    function resultsTabHtml() {
        if (!currentExperiment) return emptyState('Сначала создайте эксперимент из рекомендации.');
        const experiment = currentExperiment;
        if (experiment.conclusion) return conclusionHtml(experiment);
        if (experiment.status !== 'RUNNING') return `${statusStepper(experiment.status)}${emptyState('Форма факта откроется только после подтверждённого запуска.')}`;
        return `${statusStepper(experiment.status)}<form id="outcomeForm" class="space-y-4">
            <section class="rounded-2xl bg-white border border-gray-100 p-5"><h3 class="text-xl font-extrabold">Фактические показатели</h3><p class="text-sm text-gray-500 mt-2">Не копируйте прогноз. Внесите реальные данные за сопоставимый период для baseline, тестовой и контрольной групп.</p>
                <div class="overflow-x-auto mt-4"><table class="w-full min-w-[720px] text-sm"><thead><tr class="text-left text-xs text-gray-400"><th class="p-2">Метрика</th><th class="p-2">До теста</th><th class="p-2">Тестовая группа</th><th class="p-2">Контрольная группа</th></tr></thead><tbody>${experiment.outcome_schema.map((field) => outcomeRow(field)).join('')}</tbody></table></div>
            </section>
            <section class="rounded-2xl bg-white border border-gray-100 p-5 grid md:grid-cols-2 gap-4">
                <label class="text-sm font-bold">Дополнительные расходы, ₽<input name="additional_costs" type="number" min="0" value="0" class="mt-2 w-full rounded-xl border border-gray-200 p-3 font-normal"></label>
                <label class="text-sm font-bold">Источник данных<select name="data_source" class="mt-2 w-full rounded-xl border border-gray-200 p-3 font-normal"><option>BANK</option><option>CRM</option><option>MANUAL</option><option selected>MIXED</option></select></label>
                <label class="text-sm font-bold md:col-span-2">Внешние события<textarea name="external_events" placeholder="Праздник, погода, сбой поставок — или оставьте пустым" class="mt-2 w-full rounded-xl border border-gray-200 p-3 font-normal"></textarea></label>
                <label class="flex items-center gap-2 text-sm font-bold"><input name="stopped_early" type="checkbox" class="accent-red-600"> Тест остановлен досрочно</label>
            </section>
            <button type="submit" class="px-6 py-3 bg-alfa-red text-white rounded-xl font-bold">Рассчитать итог и следующее действие</button>
        </form>`;
    }

    function outcomeRow(field) {
        const required = field.required ? 'required' : '';
        const unit = escapeHtml(field.unit);
        const baseline = baselineFor(field.metric_id);
        return `<tr class="border-t border-gray-100"><td class="p-2"><b>${escapeHtml(field.label)}</b><span class="block text-[10px] text-gray-400">${escapeHtml(field.role)}</span></td><td class="p-2"><div class="relative"><input data-outcome-group="baseline" data-metric-id="${escapeHtml(field.metric_id)}" type="number" step="any" value="${baseline ?? ''}" ${required} class="w-full rounded-lg border border-gray-200 p-2 pr-10"><span class="absolute right-2 top-2 text-xs text-gray-400">${unit}</span></div></td><td class="p-2"><div class="relative"><input data-outcome-group="test" data-metric-id="${escapeHtml(field.metric_id)}" type="number" step="any" ${required} placeholder="Факт" class="w-full rounded-lg border border-gray-200 p-2 pr-10"><span class="absolute right-2 top-2 text-xs text-gray-400">${unit}</span></div></td><td class="p-2"><div class="relative"><input data-outcome-group="control" data-metric-id="${escapeHtml(field.metric_id)}" type="number" step="any" ${required} placeholder="Факт" class="w-full rounded-lg border border-gray-200 p-2 pr-10"><span class="absolute right-2 top-2 text-xs text-gray-400">${unit}</span></div></td></tr>`;
    }

    function baselineFor(metricId) {
        if (!currentDecision) return '';
        const state = currentDecision.business_state;
        let value = state[metricId] && state[metricId].value;
        if (value === undefined && state.industry_metrics[metricId]) value = state.industry_metrics[metricId].value;
        if (metricId === 'profit') value = Number(state.revenue.value || 0) * Number(state.contribution_margin.value || 0);
        if (value === undefined || value === null) return '';
        const field = currentExperiment.outcome_schema.find((item) => item.metric_id === metricId);
        return field && field.unit === '%' ? (Number(value) * 100).toFixed(1) : Math.round(Number(value));
    }

    function detailsTabHtml() {
        if (!currentDecision) return emptyState('Технические детали появятся после расчёта.');
        const card = currentDecision.best_candidates[0];
        if (!card) return blockedHtml(currentDecision);
        return `<section class="space-y-4 max-w-5xl mx-auto">
            <div class="rounded-2xl bg-white border border-gray-100 p-5"><h3 class="text-xl font-extrabold">Monte Carlo и риск</h3><div class="grid grid-cols-2 md:grid-cols-4 gap-3 mt-4">${statCard('P10', api.formatCurrency(card.p10), 'fa-arrow-down')}${statCard('P50', api.formatCurrency(card.p50), 'fa-minus')}${statCard('P90', api.formatCurrency(card.p90), 'fa-arrow-up')}${statCard('CVaR10', api.formatCurrency(card.cvar10_loss), 'fa-triangle-exclamation')}</div><p class="text-xs text-gray-500 mt-3">CVaR10 — средний убыток в худших 10% сценариев; максимум наблюдаемого убытка ${api.formatCurrency(card.simulation.max_observed_loss)}. ${card.simulation.runs.toLocaleString('ru-RU')} прогонов · seed ${card.simulation.seed}.</p></div>
            <div class="rounded-2xl bg-white border border-gray-100 p-5"><h3 class="text-xl font-extrabold">RAG-доказательства</h3><div class="mt-3 space-y-3">${card.evidence.map((item) => `<article class="border-l-4 border-purple-300 pl-3"><b>${escapeHtml(item.title)}</b><div class="text-sm text-gray-600 mt-1">${escapeHtml(item.excerpt)}</div><div class="text-xs text-purple-600 mt-1">${escapeHtml(item.source_name)} · ${Math.round(item.relevance_score * 100)}%</div></article>`).join('') || '<p class="text-sm text-gray-500">Релевантные документы не найдены.</p>'}</div></div>
            <div class="rounded-2xl bg-white border border-gray-100 p-5"><h3 class="text-xl font-extrabold">Bayesian posterior</h3><div class="grid md:grid-cols-2 gap-3 mt-3">${card.bayesian_updates.map((item) => `<div class="rounded-xl bg-purple-50 p-3 text-sm"><b>${escapeHtml(item.metric)}</b><br>μ ${Number(item.posterior_mean).toFixed(3)} ± ${Number(item.posterior_std).toFixed(3)} · наблюдений ${item.observation_count}</div>`).join('')}</div></div>
            <div class="rounded-2xl bg-white border border-gray-100 p-5"><h3 class="text-xl font-extrabold">Как принято решение</h3><div class="grid md:grid-cols-3 gap-3 mt-4"><div><b class="text-sm">Факты</b><ul class="mt-2 text-xs text-gray-600 space-y-1">${currentDecision.decision_trace.facts_used.map((item) => `<li>• ${escapeHtml(item)}</li>`).join('')}</ul></div><div><b class="text-sm">Правила</b><ul class="mt-2 text-xs text-gray-600 space-y-1">${currentDecision.decision_trace.rules_fired.map((item) => `<li>• ${escapeHtml(item)}</li>`).join('')}</ul></div><div><b class="text-sm">Шаги агента</b><ul class="mt-2 text-xs text-gray-600 space-y-1">${currentDecision.decision_trace.agent_steps.map((item) => `<li><b>${escapeHtml(item.task)}</b> · ${escapeHtml(item.status)}<br>${escapeHtml(item.summary)}</li>`).join('')}</ul></div></div><div class="mt-3 text-[11px] text-gray-400">Контракт ${escapeHtml(currentDecision.decision_trace.contract_hash.slice(0, 12))}… · это Decision Trace, а не скрытая цепочка рассуждений.</div></div>
            <details class="rounded-2xl bg-white border border-gray-100 p-5"><summary class="cursor-pointer font-bold">Технический JSON для аудита</summary><pre class="mt-3 text-xs whitespace-pre-wrap overflow-x-auto">${escapeHtml(JSON.stringify(currentDecision.decision_trace, null, 2))}</pre></details>
        </section>`;
    }

    function blockedHtml(decision) {
        if (!decision.blocked_candidates.length) return '';
        return `<details class="mt-4 rounded-2xl bg-red-50 border border-red-100 p-4"><summary class="cursor-pointer font-bold text-red-800">Отклонённые сценарии (${decision.blocked_candidates.length})</summary><div class="mt-3 space-y-2 text-sm">${decision.blocked_candidates.map((item) => `<div><b>${escapeHtml(item.name)}</b><br>${item.reasons.map(escapeHtml).join('<br>')}</div>`).join('')}</div></details>`;
    }

    function statusStepper(status) {
        const steps = ['DRAFT', 'PREPARING', 'READY', 'RUNNING', 'COMPLETED'];
        const labels = { DRAFT: 'Принят', PREPARING: 'Подготовка', READY: 'Готов', RUNNING: 'Выполняется', COMPLETED: 'Завершён', STOPPED: 'Остановлен' };
        const index = status === 'STOPPED' ? 4 : steps.indexOf(status);
        return `<section class="rounded-2xl bg-white border border-gray-100 p-4 mb-4"><div class="flex items-center gap-1 overflow-x-auto">${steps.map((step, stepIndex) => `<div class="flex items-center flex-1 min-w-[105px]"><div class="w-7 h-7 rounded-full flex items-center justify-center text-xs font-extrabold ${stepIndex <= index ? (status === 'STOPPED' && stepIndex === 4 ? 'bg-red-600 text-white' : 'bg-green-600 text-white') : 'bg-gray-100 text-gray-400'}">${stepIndex + 1}</div><span class="ml-2 text-xs font-bold ${stepIndex <= index ? 'text-gray-800' : 'text-gray-400'}">${escapeHtml(status === 'STOPPED' && stepIndex === 4 ? labels.STOPPED : labels[step])}</span>${stepIndex < steps.length - 1 ? '<div class="h-px bg-gray-200 flex-1 mx-2"></div>' : ''}</div>`).join('')}</div></section>`;
    }

    function sprintHeroHtml(experiment) {
        const labels = { DRAFT: 'Спринт принят', PREPARING: 'Идёт подготовка', READY: 'Готов к запуску', RUNNING: 'Спринт в работе', COMPLETED: 'Спринт завершён', STOPPED: 'Спринт остановлен' };
        const required = experiment.execution_plan.filter((task) => task.required);
        const done = required.filter((task) => task.status === 'DONE').length;
        const next = experiment.execution_plan.find((task) => task.status !== 'DONE');
        return `<section class="rounded-[24px] bg-gradient-to-br from-[#171717] via-[#2A1715] to-[#641B14] text-white p-5 md:p-6 mb-4 relative overflow-hidden">
            <div class="absolute -right-12 -top-16 w-48 h-48 rounded-full bg-alfa-red/30 blur-3xl"></div>
            <div class="relative z-10 flex flex-col md:flex-row md:items-center md:justify-between gap-5"><div><div class="text-[10px] font-extrabold uppercase tracking-[0.14em] text-red-300">${escapeHtml(labels[experiment.status] || experiment.status)}</div><h3 class="text-2xl font-extrabold mt-2">${escapeHtml(experiment.action.title)}</h3><p class="text-sm text-white/60 mt-2">${done}/${required.length} обязательных шагов · ${experiment.action.duration_days} дней · ${api.formatCurrency(experiment.action.budget)}</p></div><a href="alfa-league.html" class="rounded-xl bg-white text-gray-900 px-4 py-3 text-sm font-extrabold hover:bg-gray-100 shrink-0"><i class="fa-solid fa-house mr-2 text-alfa-red"></i>На главный экран</a></div>
            <div class="relative z-10 mt-5 rounded-xl bg-white/10 p-3 flex items-center justify-between gap-3"><div><span class="text-[10px] font-extrabold uppercase text-white/40">Следующее действие</span><b class="block text-sm mt-1">${escapeHtml(next ? next.title : 'Открыть итог')}</b></div><i class="fa-solid fa-arrow-right text-red-300"></i></div>
        </section>`;
    }

    function conclusionHtml(experiment) {
        const conclusion = experiment.conclusion;
        const colors = { SCALE: 'bg-green-50 border-green-200 text-green-900', ITERATE: 'bg-amber-50 border-amber-200 text-amber-900', CONTINUE: 'bg-blue-50 border-blue-200 text-blue-900', STOP: 'bg-red-50 border-red-200 text-red-900' };
        return `${statusStepper(experiment.status)}<section class="rounded-[24px] border p-6 ${colors[conclusion.verdict]}"><div class="text-xs font-extrabold uppercase tracking-wide">${escapeHtml(conclusion.verdict)}</div><h3 class="text-2xl font-extrabold mt-2">${escapeHtml(conclusion.headline)}</h3><p class="mt-3">${escapeHtml(conclusion.explanation)}</p><div class="grid md:grid-cols-2 gap-3 mt-5"><div class="rounded-xl bg-white/70 p-4"><span class="text-xs opacity-70">Фактическая маржинальная прибыль</span><b class="block text-xl mt-1">${api.formatCurrency(conclusion.economic_effect)}</b></div><div class="rounded-xl bg-white/70 p-4"><span class="text-xs opacity-70">Изменение главной метрики</span><b class="block text-xl mt-1">${conclusion.primary_metric_effect === null ? 'недостаточно данных' : api.formatPercent(conclusion.primary_metric_effect)}</b></div></div><h4 class="font-bold mt-5">Что делать дальше</h4><ol class="mt-2 space-y-2">${conclusion.next_actions.map((item, index) => `<li class="flex gap-2"><b>${index + 1}.</b><span>${escapeHtml(item)}</span></li>`).join('')}</ol></section>${experiment.bayesian_update ? `<section class="mt-4 rounded-2xl bg-purple-50 p-4 text-purple-900"><b>Модель стала точнее</b><p class="text-sm mt-1">Posterior ${escapeHtml(experiment.bayesian_update.metric)}: μ ${Number(experiment.bayesian_update.posterior_mean).toFixed(3)} ± ${Number(experiment.bayesian_update.posterior_std).toFixed(3)} · наблюдений ${experiment.bayesian_update.observation_count}.</p></section>` : ''}`;
    }

    function statCard(label, value, icon) {
        return `<div class="rounded-xl bg-gray-50 border border-gray-100 p-3"><i class="fa-solid ${icon} text-alfa-red text-xs"></i><span class="text-xs text-gray-400 block mt-2">${escapeHtml(label)}</span><b class="block mt-1">${escapeHtml(value)}</b></div>`;
    }

    function emptyState(text) {
        return `<div class="rounded-2xl bg-white border border-gray-100 p-8 text-center text-gray-500"><i class="fa-regular fa-compass text-3xl text-gray-300"></i><p class="mt-3">${escapeHtml(text)}</p></div>`;
    }

    function openDecision(tab = 'recommendation') {
        activeTab = tab;
        modal.classList.add('active');
        modal.setAttribute('aria-hidden', 'false');
        document.body.style.overflow = 'hidden';
        renderActiveTab();
    }

    function closeDecision() {
        modal.classList.remove('active');
        modal.setAttribute('aria-hidden', 'true');
        document.body.style.overflow = '';
    }

    function renderActiveTab() {
        tabs.querySelectorAll('[data-tab]').forEach((button) => button.classList.toggle('active', button.dataset.tab === activeTab));
        const title = (currentDecision && currentDecision.recommendation && currentDecision.recommendation.headline)
            || (currentExperiment && currentExperiment.action.title)
            || 'Результат моделирования';
        modalTitle.textContent = title;
        const renderers = {
            recommendation: recommendationTabHtml,
            plan: planTabHtml,
            experiment: experimentTabHtml,
            results: resultsTabHtml,
            details: detailsTabHtml,
        };
        modalContent.innerHTML = renderers[activeTab]();
        const outcomeForm = document.getElementById('outcomeForm');
        if (outcomeForm) outcomeForm.addEventListener('submit', submitOutcome);
    }

    async function prepareExperiment() {
        if (currentExperiment) {
            activeTab = 'experiment';
            renderActiveTab();
            return;
        }
        const rec = currentDecision && currentDecision.recommendation;
        if (!rec) return;
        modalContent.innerHTML = emptyState('Принимаю спринт и сохраняю его в Лиге…');
        try {
            currentExperiment = await api.createExperiment(rec.candidate_id);
            activeTab = 'experiment';
            renderActiveTab();
        } catch (error) {
            modalContent.innerHTML = `<div class="rounded-2xl bg-red-50 p-4 text-red-800">${escapeHtml(error.message)}</div>`;
        }
    }

    async function toggleTask(input) {
        input.disabled = true;
        try {
            currentExperiment = await api.updateExperimentTask(currentExperiment.experiment_id, input.dataset.taskId, input.checked);
            renderActiveTab();
        } catch (error) {
            input.checked = !input.checked;
            input.disabled = false;
            window.alert(error.message);
        }
    }

    async function launchExperiment() {
        modalContent.innerHTML = emptyState('Фиксирую baseline и подтверждаю запуск…');
        try {
            currentExperiment = await api.launchExperiment(currentExperiment.experiment_id);
            renderActiveTab();
        } catch (error) {
            modalContent.innerHTML = `<div class="rounded-2xl bg-red-50 p-4 text-red-800">${escapeHtml(error.message)}</div>`;
        }
    }

    async function submitOutcome(event) {
        event.preventDefault();
        const form = event.currentTarget;
        if (!form.checkValidity()) {
            form.reportValidity();
            return;
        }
        const metrics = { baseline: {}, test: {}, control: {} };
        form.querySelectorAll('[data-outcome-group]').forEach((input) => {
            if (input.value !== '') metrics[input.dataset.outcomeGroup][input.dataset.metricId] = Number(input.value);
        });
        const data = new FormData(form);
        modalContent.innerHTML = emptyState('Сравниваю группы, считаю экономический эффект и обновляю Bayesian posterior…');
        try {
            currentExperiment = await api.recordExperimentOutcome(currentExperiment.experiment_id, {
                baseline_metrics: metrics.baseline,
                test_metrics: metrics.test,
                control_metrics: metrics.control,
                additional_costs: Number(data.get('additional_costs') || 0),
                external_events: data.get('external_events') || null,
                data_source: data.get('data_source'),
                stopped_early: data.get('stopped_early') === 'on',
            });
            renderActiveTab();
        } catch (error) {
            modalContent.innerHTML = `<div class="rounded-2xl bg-red-50 p-4 text-red-800">${escapeHtml(error.message)}</div>`;
        }
    }

    async function loadWorkspace() {
        setApiStatus('loading', 'Загружаю отраслевой профиль');
        try {
            [workspace, agentStatus] = await Promise.all([api.getWorkspace(), api.getAgentStatus()]);
            document.getElementById('profileBusinessName').textContent = workspace.business_name;
            document.getElementById('profileBusinessKind').textContent = workspace.industry_label;
            renderScenarioOptions();
            renderParameterGroups();
            setApiStatus('ready', `${workspace.industry_label}: ${agentStatus.ready ? 'AI-адаптер готов' : 'безопасный fallback'}`);
            const params = new URLSearchParams(window.location.search);
            const experimentId = params.get('experiment');
            const prompt = params.get('prompt');
            if (prompt) chatInput.value = prompt;
            if (experimentId) {
                currentExperiment = await api.getExperiment(experimentId);
                openDecision(currentExperiment.conclusion ? 'results' : 'experiment');
            }
            if (!experimentId) window.setTimeout(() => startAssistantTour(false), 320);
        } catch (error) {
            setApiStatus('error', 'Профиль не найден');
            if (error.status === 404) {
                api.clearBusinessId();
                window.location.replace('alfa-reg.html');
                return;
            }
            activeSession().messages.push({ sender: 'error', text: error.message });
            renderMessages();
        }
    }

    async function checkDataReadiness() {
        checkDataButton.disabled = true;
        checkDataButton.textContent = 'Проверяю…';
        try {
            lastReadiness = await api.getDataReadiness();
            currentDecision = null;
            currentExperiment = null;
            openDecision('recommendation');
        } catch (error) {
            activeSession().messages.push({ sender: 'error', text: error.message });
            renderMessages();
        } finally {
            checkDataButton.disabled = false;
            checkDataButton.textContent = 'Проверить данные';
        }
    }

    function toggleHistory() {
        sidebar.classList.toggle('active');
        sidebarOverlay.classList.toggle('active');
        if (sidebar.classList.contains('active')) updateHistoryUI();
    }

    function updateHistoryUI() {
        historyList.innerHTML = '';
        [...chatSessions].reverse().forEach((session) => {
            const button = document.createElement('button');
            const isActive = session.id === activeSessionId;
            button.type = 'button';
            button.className = `text-left p-3 rounded-xl transition border ${isActive ? 'bg-alfa-lightRed border-red-200 shadow-sm' : 'hover:bg-gray-50 border-transparent hover:border-gray-200'}`;
            button.innerHTML = `<div class="font-semibold text-sm truncate ${isActive ? 'text-alfa-red' : 'text-gray-800'}">${escapeHtml(session.title)}</div><div class="text-xs ${isActive ? 'text-red-400' : 'text-gray-400'} mt-1">${escapeHtml(session.date)} · ${session.messages.length} сообщ.</div>`;
            button.addEventListener('click', () => {
                activeSessionId = session.id;
                renderMessages();
                updateHistoryUI();
                if (window.innerWidth < 1024) toggleHistory();
            });
            historyList.appendChild(button);
        });
    }

    function createNewChat() {
        const session = newSession('Новое моделирование');
        chatSessions.push(session);
        activeSessionId = session.id;
        currentDecision = null;
        currentExperiment = null;
        renderMessages();
        updateHistoryUI();
    }

    chatInput.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') {
            event.preventDefault();
            sendDataToAI();
        }
    });
    scenarioGallery.addEventListener('click', (event) => {
        const card = event.target.closest('[data-scenario-id]');
        if (!card) return;
        scenarioType.value = card.dataset.scenarioId;
        const scenario = workspace.scenarios.find((item) => item.scenario_id === card.dataset.scenarioId);
        if (scenario) chatInput.placeholder = scenario.suggested_prompt;
        updateScenarioVisibility();
    });
    chatMessages.addEventListener('click', (event) => {
        const button = event.target.closest('[data-action="open-decision"]');
        if (button) openDecision(button.dataset.tab || 'recommendation');
    });
    scenarioType.addEventListener('change', updateScenarioVisibility);
    searchInput.addEventListener('input', filterParameters);
    modalClose.addEventListener('click', closeDecision);
    modal.addEventListener('click', (event) => { if (event.target === modal) closeDecision(); });
    tabs.addEventListener('click', (event) => {
        const button = event.target.closest('[data-tab]');
        if (button) {
            activeTab = button.dataset.tab;
            renderActiveTab();
        }
    });
    modalContent.addEventListener('click', (event) => {
        const button = event.target.closest('button[data-action]');
        if (!button) return;
        if (button.dataset.action === 'prepare-experiment') prepareExperiment();
        if (button.dataset.action === 'launch-experiment') launchExperiment();
        if (button.dataset.action === 'show-tab') {
            activeTab = button.dataset.tab;
            renderActiveTab();
        }
        if (button.dataset.action === 'close-and-model') {
            closeDecision();
            chatInput.focus();
        }
    });
    modalContent.addEventListener('change', (event) => {
        const input = event.target.closest('input[data-action="task-toggle"]');
        if (input) toggleTask(input);
    });
    checkDataButton.addEventListener('click', checkDataReadiness);
    runModelButton.addEventListener('click', sendDataToAI);
    startTourButton.addEventListener('click', () => startAssistantTour(true));

    window.resetSliders = resetSliders;
    window.sendDataToAI = sendDataToAI;
    window.toggleHistory = toggleHistory;
    window.createNewChat = createNewChat;

    renderMessages();
    loadWorkspace();
})();
