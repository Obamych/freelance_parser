const telegram = window.Telegram?.WebApp;
const initData = telegram?.initData;
const tabs = document.querySelector('#tabs');
const controls = document.querySelector('#controls');
const search = document.querySelector('#search');
const query = document.querySelector('#query');
const filtersToggle = document.querySelector('#filters-toggle');
const filterPanel = document.querySelector('#filter-panel');
const activeFilters = document.querySelector('#active-filters');
const filterSaveError = document.querySelector('#filter-save-error');
const retryFilters = document.querySelector('#retry-filters');
const allSources = document.querySelector('#all-sources');
const sourceChoices = document.querySelectorAll('#sources input');
const sort = document.querySelector('#sort');
const payment = document.querySelector('#payment');
const minimum = document.querySelector('#minimum');
const newFilter = document.querySelector('#new-filter');
const newOnly = document.querySelector('#new-only');
const responseFilter = document.querySelector('#response-filter');
const awaitingResponse = document.querySelector('#awaiting-response');
const hiddenOrders = document.querySelector('#hidden-orders');
const hideNotice = document.querySelector('#hide-notice');
const undoHide = document.querySelector('#undo-hide');
const dismissHide = document.querySelector('#dismiss-hide');
const feed = document.querySelector('#feed');
const saved = document.querySelector('#saved');
const refresh = document.querySelector('#refresh');
const notice = document.querySelector('#notice');
const clear = document.querySelector('#clear');
const actionError = document.querySelector('#action-error');
const retry = document.querySelector('#retry');
const list = document.querySelector('#orders');
const pagination = document.querySelector('#pagination');
const pageSize = 10;
const rubles = new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'RUB', maximumFractionDigits: 2, minimumFractionDigits: 0 });
const sourceIcons = new Map([
    ['Kwork', 'icons/kwork.png'],
    ['Freelance.ru', 'icons/freelance.png'],
]);
const defaultFilters = { q: '', sources: [], sort: 'recent', payment: '', minimum: '', newOnly: false, awaitingResponse: false };
const views = {
    feed: { ...defaultFilters, page: 1 },
    saved: { ...defaultFilters, page: 1 },
    hidden: { ...defaultFilters, page: 1 },
};
const pendingFilters = new Map();
const writingFilters = new Set();
const visitId = crypto.randomUUID();
let filtersLoaded = false;
let previousId;
let showingSaved = false;
let showingHidden = false;
let lastHiddenOrder;
let records = null;
let orders = [];
let currentRequest;
const saving = new Set();
const changingVisibility = new Set();
const markingResponse = new Set();

async function api(path, options = {}) {
    const response = await fetch(path, {
        ...options,
        headers: { 'X-Telegram-Init-Data': initData, ...options.headers },
        cache: 'no-store',
        redirect: 'error',
    });
    if (response.status === 401) throw new Error('Открой ленту заново из чата с ботом.');
    if ((response.status === 404 || response.status === 405) && path.startsWith('api/visit?')) return null;
    if (response.status === 404) throw new Error('Заказ больше не найден. Обнови список.');
    if (!response.ok) throw new Error('Не удалось загрузить данные. Попробуй ещё раз.');
    return response.json();
}

function addText(parent, tag, text, className) {
    const element = document.createElement(tag);
    element.textContent = text;
    if (className) element.className = className;
    parent.append(element);
    return element;
}

function timestamp(value) {
    if (!value) return NaN;
    const local = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?$/.test(value);
    return Date.parse(local ? value + '+03:00' : value);
}

function dateLabel(value) {
    const date = new Date(timestamp(value));
    if (Number.isNaN(date.getTime())) return '';
    const formatted = date.toLocaleString('ru-RU', {
        timeZone: 'Europe/Moscow', day: '2-digit', month: '2-digit', year: 'numeric',
        hour: '2-digit', minute: '2-digit',
    });
    return `${formatted.replace(',', '')} МСК`;
}

function orderTime(order) {
    const published = timestamp(order.published_at);
    return Number.isFinite(published) ? published : timestamp(order.found_at) || 0;
}

function budgetAmount(value, unit) {
    const text = (value || '').trim();
    const match = /^(?:до\s+)?(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)([,.]\d{1,2})?\s*(?:₽|руб\.?|RUB)(?:\s*\/\s*(заказ|час))?$/i.exec(text);
    if (!match) return null;
    if ((match[3]?.toLowerCase() === 'час') !== (unit === 'hour')) return null;
    const amount = Number(match[1].replace(/\s/g, '') + (match[2] || '').replace(',', '.'));
    return Number.isFinite(amount) && amount > 0 ? amount : null;
}

function orderLink(value) {
    try {
        const url = new URL(value);
        if (url.protocol === 'https:' && !url.username && !url.password && !url.port
            && ['kwork.ru', 'www.kwork.ru', 'freelance.ru', 'www.freelance.ru', 'fl.ru', 'www.fl.ru'].includes(url.hostname)) return url.href;
    } catch {
        return null;
    }
    return null;
}

function isNewOrder(order) {
    return Number.isInteger(previousId) && order.id > previousId;
}

function card(order) {
    const article = document.createElement('article');
    article.dataset.orderId = order.id;
    const heading = addText(article, 'div', '', 'order-heading');
    const title = addText(heading, 'h2', '');
    const link = orderLink(order.url);
    if (link) {
        const open = addText(title, 'a', order.title, 'open');
        open.href = link;
        open.target = '_blank';
        open.rel = 'noopener noreferrer';
        if (telegram?.openLink) open.addEventListener('click', event => {
            event.preventDefault();
            telegram.openLink(link);
        });
    } else {
        title.textContent = order.title;
    }
    const button = addText(heading, 'button', '', 'favorite-button');
    button.type = 'button';
    favoriteLabel(button, order.is_favorite);
    button.disabled = saving.has(order.id);
    button.addEventListener('click', () => toggleFavorite(order, button));
    const meta = addText(article, 'div', '', 'card-meta');
    const context = addText(meta, 'div', '', 'order-context');
    const source = addText(context, 'span', order.source, 'source');
    const iconPath = sourceIcons.get(order.source);
    if (iconPath) {
        const iconBox = document.createElement('span');
        iconBox.className = 'source-icon';
        if (order.source === 'Kwork') iconBox.classList.add('source-icon-kwork');
        const icon = document.createElement('img');
        icon.src = iconPath;
        icon.alt = '';
        icon.width = 16;
        icon.height = 16;
        iconBox.append(icon);
        source.prepend(iconBox);
    } else if (order.source === 'FL.ru') {
        const icon = document.createElement('span');
        icon.className = 'source-icon source-icon-flru';
        icon.textContent = 'FL';
        icon.setAttribute('aria-hidden', 'true');
        source.prepend(icon);
    }
    const published = dateLabel(order.published_at);
    if (published) addText(context, 'span', published, 'order-date').setAttribute('aria-label', `Опубликовано ${published}`);
    if (!showingSaved && !showingHidden && isNewOrder(order)) addText(context, 'span', 'Новое', 'order-badge new-badge');
    if (order.responded) addText(context, 'span', 'Откликнулся', 'order-badge response-badge');
    addText(meta, 'span', order.budget || 'Бюджет не указан', 'budget');
    if (order.status === 'inactive') addText(article, 'p', 'Неактивен при последнем сборе', 'meta');
    if (order.status !== 'inactive' && !order.is_current) addText(article, 'p', 'Заказ пропал из списка биржи. Неизвестно, закрылся ли он.', 'meta');
    const lastSeen = dateLabel(order.last_seen);
    const actions = addText(article, 'div', '', 'order-actions');
    const details = addText(actions, 'details', '', 'details');
    addText(details, 'summary', 'Подробнее');
    if (order.description) {
        const text = order.description.length > 700 ? order.description.slice(0, 700) + '...' : order.description;
        addText(details, 'p', text, 'description');
    }
    addText(details, 'p', published ? `Опубликовано ${published}` : 'Дата публикации не указана', 'meta');
    if (lastSeen) addText(details, 'p', `Бот видел заказ ${lastSeen}`, 'meta');
    if (order.status === 'open' && order.is_current) addText(details, 'p', 'Открыт при последнем сборе', 'meta');
    if (order.status !== 'open' && order.status !== 'inactive') addText(details, 'p', 'Статус заказа неизвестен', 'meta');
    const buttons = addText(actions, 'div', '', 'order-buttons');
    if (!showingHidden) {
        const label = order.responded ? 'Снять отметку' : 'Откликнулся';
        const responseButton = addText(buttons, 'button', label, 'response-button');
        responseButton.type = 'button';
        responseButton.setAttribute('aria-label', order.responded ? `Снять отметку об отклике: ${order.title}` : `Откликнулся: ${order.title}`);
        responseButton.disabled = markingResponse.has(order.id);
        responseButton.addEventListener('click', () => toggleResponse(order, responseButton));
    }
    if (!showingSaved) {
        const hidden = !showingHidden;
        const label = hidden ? 'Скрыть' : 'Вернуть';
        const visibilityButton = addText(buttons, 'button', label, 'hide-button');
        visibilityButton.type = 'button';
        visibilityButton.setAttribute('aria-label', `${label} заказ: ${order.title}`);
        visibilityButton.disabled = changingVisibility.has(order.id);
        visibilityButton.addEventListener('click', () => changeVisibility(order, hidden, visibilityButton));
    }
    return article;
}

function favoriteLabel(button, favorite) {
    const label = favorite ? 'Убрать из избранного' : 'Добавить в избранное';
    button.textContent = favorite ? '★' : '☆';
    button.title = label;
    button.setAttribute('aria-pressed', String(favorite));
    button.setAttribute('aria-label', label);
}

function activeView() {
    if (showingHidden) return views.hidden;
    return showingSaved ? views.saved : views.feed;
}

function toggleFilters(open) {
    filterPanel.hidden = !open;
    filtersToggle.setAttribute('aria-expanded', String(open));
}

async function writeFilters(section) {
    if (writingFilters.has(section)) return;
    writingFilters.add(section);
    try {
        while (pendingFilters.has(section)) {
            const body = pendingFilters.get(section);
            await api(`api/filters/${section}`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                keepalive: true,
                body,
            });
            if (pendingFilters.get(section) === body) pendingFilters.delete(section);
        }
    } catch {
        filterSaveError.hidden = false;
    } finally {
        writingFilters.delete(section);
        if (!pendingFilters.size) filterSaveError.hidden = true;
    }
}

function updateFilters(changes) {
    const view = activeView();
    const reload = ('q' in changes && changes.q !== view.q)
        || ('sources' in changes && changes.sources.join(',') !== view.sources.join(','));
    Object.assign(view, changes, { page: 1 });
    if ('q' in changes) query.value = view.q;
    if (!showingHidden) {
        const { q, sources, sort, payment, minimum, newOnly, awaitingResponse } = view;
        const section = showingSaved ? 'saved' : 'feed';
        pendingFilters.set(section, JSON.stringify({
            q, sources, sort, payment, minimum: minimum === '' ? null : Number(minimum),
            new_only: newOnly, awaiting_response: awaitingResponse,
        }));
        writeFilters(section);
    }
    if (reload) loadOrders();
    else applyFilters();
}

function showFilters() {
    const view = activeView();
    const labels = [];
    if (view.q) labels.push([view.q, { q: '' }]);
    allSources.setAttribute('aria-pressed', String(!view.sources.length));
    for (const choice of sourceChoices) {
        choice.checked = view.sources.includes(choice.value);
        if (choice.checked) {
            labels.push([choice.labels[0].textContent.trim(), { sources: view.sources.filter(value => value !== choice.value) }]);
        }
    }
    sort.value = view.sort;
    payment.value = view.payment;
    if (minimum.value !== view.minimum) minimum.value = view.minimum;
    newFilter.hidden = showingSaved || showingHidden || previousId === undefined;
    newOnly.checked = view.newOnly;
    responseFilter.hidden = !showingSaved;
    awaitingResponse.checked = view.awaitingResponse;
    hiddenOrders.hidden = showingSaved;
    hiddenOrders.setAttribute('aria-pressed', String(showingHidden));
    hiddenOrders.textContent = showingHidden ? 'Вернуться в ленту' : 'Показать скрытые';
    if (view.minimum) {
        const unit = view.payment === 'hour' ? 'за час' : 'за заказ';
        labels.push([`От ${rubles.format(Number(view.minimum))} ${unit}`, { payment: '', minimum: '' }]);
    } else if (view.payment) {
        labels.push([payment.selectedOptions[0].textContent, { payment: '' }]);
    }
    if (view.sort !== 'recent') labels.push([sort.selectedOptions[0].textContent, { sort: 'recent' }]);
    if (view.newOnly) labels.push(['Новые с прошлого захода', { newOnly: false }]);
    if (view.awaitingResponse) labels.push(['Ждут отклика', { awaitingResponse: false }]);
    if (showingHidden) labels.push(['Скрытые заказы', null]);
    activeFilters.replaceChildren();
    for (const [label, changes] of labels) {
        const item = addText(activeFilters, 'li', '');
        const button = addText(item, 'button', '');
        button.type = 'button';
        button.setAttribute('aria-label', `Снять условие: ${label}`);
        addText(button, 'span', label, 'filter-chip-text');
        addText(button, 'span', '×', 'filter-chip-close').setAttribute('aria-hidden', 'true');
        button.addEventListener('click', () => {
            if (changes) updateFilters(changes);
            else switchHidden(false);
            filtersToggle.focus();
        });
    }
    activeFilters.hidden = labels.length === 0;
    clear.hidden = labels.length === Number(showingHidden) && !query.value;
}

function applyFilters() {
    showFilters();
    if (records === null) return;
    const view = activeView();
    const searchText = view.q.toLowerCase();
    const rows = records.map(order => ({
        order, time: orderTime(order), price: budgetAmount(order.budget, view.payment),
        titleMatch: order.title.toLowerCase().includes(searchText),
    }));
    const filtered = rows.filter(row =>
        (!view.newOnly || isNewOrder(row.order))
        && (!view.awaitingResponse || !row.order.responded)
        && (!view.payment || (row.price !== null && row.price >= Number(view.minimum)))
    );
    filtered.sort((a, b) => {
        if (a.titleMatch !== b.titleMatch) return a.titleMatch ? -1 : 1;
        if (view.sort !== 'recent') {
            if (a.price === null && b.price !== null) return 1;
            if (b.price === null && a.price !== null) return -1;
            if (a.price !== b.price) return view.sort === 'expensive' ? b.price - a.price : a.price - b.price;
        }
        return b.time - a.time;
    });
    orders = filtered.map(row => row.order);
    render();
}

function render() {
    const view = activeView();
    const pageCount = Math.max(1, Math.ceil(orders.length / pageSize));
    view.page = Math.min(view.page, pageCount);
    const start = (view.page - 1) * pageSize;
    const pageOrders = orders.slice(start, start + pageSize);
    list.replaceChildren(...pageOrders.map(card));
    if (orders.length) {
        notice.textContent = `Заказы ${start + 1}-${start + pageOrders.length} из ${orders.length}`;
    } else if (showingHidden) {
        notice.textContent = view.q || view.sources.length || view.payment ? 'Подходящих скрытых заказов нет.' : 'Скрытых заказов пока нет.';
    } else if (view.newOnly && previousId === null) {
        notice.textContent = 'Это первый заход. При следующем открытии здесь будут новые заказы.';
    } else if (view.awaitingResponse) {
        notice.textContent = 'Нет заказов, ожидающих отклика по этим условиям.';
    } else if (showingSaved && !view.q && !view.sources.length && !view.payment) {
        notice.textContent = 'В избранном пока пусто.';
    } else if (!showingSaved && !view.q && !view.sources.length && !view.payment && !view.newOnly) {
        notice.textContent = 'Свежих заказов пока нет.';
    } else {
        notice.textContent = showingSaved ? 'Подходящих заказов в избранном нет.' : 'Подходящих заказов нет.';
    }
    renderPagination(view.page, pageCount);
}

function renderPagination(page, pageCount) {
    pagination.replaceChildren();
    pagination.hidden = pageCount === 1;
    if (pagination.hidden) return;
    let pages;
    if (pageCount <= 7) {
        pages = Array.from({ length: pageCount }, (_, index) => index + 1);
    } else if (page <= 4) {
        pages = [1, 2, 3, 4, 5, pageCount];
    } else if (page >= pageCount - 3) {
        pages = [1, pageCount - 4, pageCount - 3, pageCount - 2, pageCount - 1, pageCount];
    } else {
        pages = [1, page - 1, page, page + 1, pageCount];
    }
    let previous = 0;
    for (const number of pages) {
        if (number - previous > 1) addText(pagination, 'span', '…').setAttribute('aria-hidden', 'true');
        const button = addText(pagination, 'button', number);
        button.type = 'button';
        button.setAttribute('aria-label', `Страница ${number}`);
        if (number === page) button.setAttribute('aria-current', 'page');
        button.addEventListener('click', () => changePage(number));
        previous = number;
    }
}

function changePage(page) {
    const view = activeView();
    if (view.page === page) return;
    view.page = page;
    render();
    list.focus({ preventScroll: true });
    list.scrollIntoView();
}

async function loadOrders() {
    currentRequest?.abort();
    const request = new AbortController();
    currentRequest = request;
    records = null;
    orders = [];
    const view = activeView();
    const params = new URLSearchParams({ q: view.q });
    for (const source of view.sources) params.append('source', source);
    refresh.disabled = true;
    retry.hidden = true;
    pagination.hidden = true;
    actionError.hidden = true;
    showFilters();
    list.replaceChildren();
    notice.textContent = 'Загружаю заказы...';
    try {
        let visit;
        if (previousId === undefined && !showingSaved && !showingHidden) {
            const visitParams = new URLSearchParams(params);
            visitParams.set('visit_id', visitId);
            visit = await api(`api/visit?${visitParams}`, { method: 'POST', signal: request.signal });
        }
        params.set('saved', showingSaved);
        params.set('hidden', showingHidden);
        const data = visit?.orders ?? await api(`api/orders?${params}`, { signal: request.signal });
        if (request !== currentRequest) return;
        if (visit) previousId = visit.previous_id;
        records = data;
        applyFilters();
    } catch (error) {
        if (request !== currentRequest || error.name === 'AbortError') return;
        notice.textContent = error instanceof TypeError ? 'Не удалось загрузить заказы.' : error.message;
        retry.hidden = false;
    } finally {
        if (request === currentRequest) refresh.disabled = false;
    }
}

async function toggleFavorite(order, button) {
    if (saving.has(order.id)) return;
    saving.add(order.id);
    button.disabled = true;
    actionError.hidden = true;
    const favorite = !order.is_favorite;
    const view = currentRequest;
    try {
        await api(`api/favorites/${order.id}?favorite=${favorite}`, { method: 'POST' });
        saving.delete(order.id);
        if (view !== currentRequest || !button.isConnected) {
            await loadOrders();
            return;
        }
        order.is_favorite = favorite;
        if (showingSaved && !favorite) {
            records = records.filter(item => item.id !== order.id);
            orders = orders.filter(item => item.id !== order.id);
            render();
        } else {
            favoriteLabel(button, favorite);
        }
    } catch (error) {
        saving.delete(order.id);
        const index = orders.findIndex(item => item.id === order.id);
        const start = (activeView().page - 1) * pageSize;
        const currentButton = list.children[index - start]?.querySelector('.favorite-button');
        if (currentButton) currentButton.disabled = false;
        actionError.textContent = error instanceof TypeError ? 'Не удалось изменить избранное.' : error.message;
        actionError.hidden = false;
    }
    button.disabled = false;
}

async function toggleResponse(order, button) {
    if (markingResponse.has(order.id)) return;
    markingResponse.add(order.id);
    const hadFocus = document.activeElement === button;
    const request = currentRequest;
    button.disabled = true;
    actionError.hidden = true;
    try {
        const result = await api(`api/responses/${order.id}?responded=${!order.responded}`, { method: 'POST', keepalive: true });
        markingResponse.delete(order.id);
        if (request === currentRequest) {
            order.responded = result.responded;
            applyFilters();
        } else {
            await loadOrders();
        }
        if (hadFocus && document.activeElement === document.body) {
            const target = list.querySelector(`article[data-order-id="${order.id}"] .response-button`) || list;
            target.focus({ preventScroll: true });
        }
    } catch (error) {
        actionError.textContent = error instanceof TypeError ? 'Не удалось сохранить отметку об отклике.' : error.message;
        actionError.hidden = false;
    } finally {
        markingResponse.delete(order.id);
        button.disabled = false;
        const currentButton = list.querySelector(`article[data-order-id="${order.id}"] .response-button`);
        if (currentButton) currentButton.disabled = false;
    }
}

function closeHideNotice() {
    lastHiddenOrder = undefined;
    hideNotice.hidden = true;
}

async function changeVisibility(order, hidden, button) {
    if (changingVisibility.has(order.id)) return;
    changingVisibility.add(order.id);
    const hadFocus = document.activeElement === button;
    button.disabled = true;
    actionError.hidden = true;
    try {
        await api(`api/hidden/${order.id}?hidden=${hidden}`, { method: 'POST', keepalive: true });
        if (hidden) {
            lastHiddenOrder = order;
            hideNotice.hidden = false;
        } else if (lastHiddenOrder?.id === order.id) {
            closeHideNotice();
        }
        if (!showingSaved) await loadOrders();
        if (hadFocus && document.activeElement === document.body) {
            if (hidden) undoHide.focus({ preventScroll: true });
            else list.focus({ preventScroll: true });
        }
    } catch (error) {
        actionError.textContent = error instanceof TypeError ? 'Не удалось изменить видимость заказа.' : error.message;
        actionError.hidden = false;
    } finally {
        changingVisibility.delete(order.id);
        button.disabled = false;
        const currentButton = list.querySelector(`article[data-order-id="${order.id}"] .hide-button`);
        if (currentButton) currentButton.disabled = false;
    }
}

function switchHidden(value) {
    showingHidden = value;
    query.value = activeView().q;
    toggleFilters(false);
    window.scrollTo(0, 0);
    loadOrders();
}

function switchList(value) {
    if (showingSaved === value) {
        if (showingHidden) switchHidden(false);
        return;
    }
    showingSaved = value;
    showingHidden = false;
    feed.setAttribute('aria-pressed', String(!value));
    saved.setAttribute('aria-pressed', String(value));
    query.value = activeView().q;
    toggleFilters(false);
    window.scrollTo(0, 0);
    loadOrders();
}

async function startFeed() {
    retry.hidden = true;
    notice.textContent = 'Загружаю фильтры...';
    try {
        const savedFilters = await api('api/filters');
        for (const section of ['feed', 'saved']) {
            const saved = savedFilters[section];
            if (!saved) continue;
            const { q, source, sources, sort, payment, minimum, new_only, awaiting_response } = saved;
            Object.assign(views[section], {
                q, sources: sources?.length ? sources : (source ? [source] : []),
                sort, payment, minimum: String(minimum ?? ''),
                newOnly: new_only, awaitingResponse: awaiting_response ?? false,
            });
        }
    } catch (error) {
        notice.textContent = error instanceof TypeError ? 'Не удалось загрузить фильтры.' : error.message;
        retry.hidden = false;
        return;
    }
    filtersLoaded = true;
    query.value = activeView().q;
    tabs.hidden = false;
    controls.hidden = false;
    loadOrders();
}

function updateIconTheme() {
    const theme = telegram.colorScheme;
    if (theme === 'light' || theme === 'dark') document.documentElement.dataset.feedTheme = theme;
}

if (initData) {
    updateIconTheme();
    telegram.onEvent?.('themeChanged', updateIconTheme);
    telegram.ready();
    telegram.expand();
    filtersToggle.addEventListener('click', () => toggleFilters(filterPanel.hidden));
    controls.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || filterPanel.hidden) return;
        toggleFilters(false);
        filtersToggle.focus();
    });
    search.addEventListener('submit', event => {
        event.preventDefault();
        updateFilters({ q: query.value.trim() });
    });
    query.addEventListener('input', showFilters);
    sort.addEventListener('change', () => updateFilters({ sort: sort.value }));
    payment.addEventListener('change', () => {
        updateFilters(payment.value ? { payment: payment.value } : { payment: '', minimum: '' });
    });
    minimum.addEventListener('input', () => {
        const value = minimum.validity.valid ? minimum.value : '';
        const unit = payment.value || (value ? 'order' : '');
        updateFilters({ minimum: value, payment: unit });
    });
    newOnly.addEventListener('change', () => updateFilters({ newOnly: newOnly.checked }));
    awaitingResponse.addEventListener('change', () => updateFilters({ awaitingResponse: awaitingResponse.checked }));
    hiddenOrders.addEventListener('click', () => switchHidden(!showingHidden));
    undoHide.addEventListener('click', () => {
        if (lastHiddenOrder) changeVisibility(lastHiddenOrder, false, undoHide);
    });
    dismissHide.addEventListener('click', closeHideNotice);
    allSources.addEventListener('click', () => updateFilters({ sources: [] }));
    for (const choice of sourceChoices) {
        choice.addEventListener('change', () => {
            updateFilters({ sources: Array.from(sourceChoices).filter(input => input.checked).map(input => input.value) });
        });
    }
    clear.addEventListener('click', () => updateFilters(defaultFilters));
    retryFilters.addEventListener('click', () => {
        for (const section of pendingFilters.keys()) writeFilters(section);
    });
    feed.addEventListener('click', () => switchList(false));
    saved.addEventListener('click', () => switchList(true));
    refresh.addEventListener('click', () => loadOrders());
    retry.addEventListener('click', () => filtersLoaded ? loadOrders() : startFeed());
    startFeed();
}
