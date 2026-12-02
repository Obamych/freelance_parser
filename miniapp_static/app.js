const telegram = window.Telegram?.WebApp;
const initData = telegram?.initData;
const tabs = document.querySelector('#tabs');
const controls = document.querySelector('#controls');
const search = document.querySelector('#search');
const query = document.querySelector('#query');
const sources = document.querySelectorAll('#sources button');
const sort = document.querySelector('#sort');
const priced = document.querySelector('#priced');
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
const views = {
    feed: { q: '', source: '', sort: 'recent', priced: false, page: 1 },
    saved: { q: '', source: '', sort: 'recent', priced: false, page: 1 },
};
let showingSaved = false;
let records = null;
let orders = [];
let currentRequest;
const saving = new Set();

async function api(path, options = {}) {
    const response = await fetch(path, {
        ...options,
        headers: { 'X-Telegram-Init-Data': initData },
        cache: 'no-store',
        redirect: 'error',
    });
    if (response.status === 401) throw new Error('Открой ленту заново из чата с ботом.');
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

function dateLabel(value) {
    if (!value) return '';
    const local = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2})(?::\d{2})?$/.exec(value);
    if (local) return `${local[3]}.${local[2]}.${local[1]} ${local[4]} (время площадки)`;
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return '';
    const formatted = date.toLocaleString('ru-RU', {
        timeZone: 'Europe/Moscow', day: '2-digit', month: '2-digit', year: 'numeric',
        hour: '2-digit', minute: '2-digit',
    });
    return `${formatted} МСК`;
}

function orderTime(order) {
    const published = order.published_at || '';
    const local = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?$/.test(published);
    // У части дат нет часового пояса. Для сортировки берём их за московское время.
    return Date.parse(local ? published + '+03:00' : published) || Date.parse(order.found_at) || 0;
}

function pricePerOrder(value) {
    const text = (value || '').trim();
    const match = /^(?:до\s+)?(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)([,.]\d{1,2})?\s*(?:₽|руб\.?|RUB)(?:\s*\/\s*заказ)?$/i.exec(text);
    if (!match) return null;
    const amount = Number(match[1].replace(/\s/g, '') + (match[2] || '').replace(',', '.'));
    return Number.isFinite(amount) && amount > 0 ? amount : null;
}

function orderLink(value) {
    try {
        const url = new URL(value);
        if (url.protocol === 'https:' && !url.username && !url.password && !url.port
            && ['kwork.ru', 'www.kwork.ru', 'freelance.ru', 'www.freelance.ru'].includes(url.hostname)) return url.href;
    } catch {
        return null;
    }
    return null;
}

function card(order) {
    const article = document.createElement('article');
    const body = addText(article, 'div', '', 'order');
    const title = addText(body, 'h2', '');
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
    const meta = addText(body, 'div', '', 'card-meta');
    addText(meta, 'span', order.source, 'source');
    addText(meta, 'span', order.budget || 'Бюджет не указан', 'budget');
    if (order.status === 'inactive') addText(body, 'p', 'Неактивен при последнем сборе', 'meta');
    if (order.status !== 'inactive' && !order.is_current) addText(body, 'p', 'Заказ пропал из списка биржи. Неизвестно, закрылся ли он.', 'meta');
    const published = dateLabel(order.published_at);
    const lastSeen = dateLabel(order.last_seen);
    const details = addText(body, 'details', '', 'details');
    addText(details, 'summary', 'Подробнее');
    if (order.description) {
        const text = order.description.length > 700 ? order.description.slice(0, 700) + '...' : order.description;
        addText(details, 'p', text, 'description');
    }
    addText(details, 'p', published ? `Опубликовано ${published}` : 'Дата публикации не указана', 'meta');
    if (lastSeen) addText(details, 'p', `Последний сбор ${lastSeen}`, 'meta');
    if (order.status === 'open' && order.is_current) addText(details, 'p', 'Открыт при последнем сборе', 'meta');
    if (order.status !== 'open' && order.status !== 'inactive') addText(details, 'p', 'Статус заказа неизвестен', 'meta');
    const button = addText(article, 'button', '', 'favorite-button');
    button.type = 'button';
    favoriteLabel(button, order.is_favorite);
    button.disabled = saving.has(order.id);
    button.addEventListener('click', () => toggleFavorite(order, button));
    return article;
}

function favoriteLabel(button, favorite) {
    const label = favorite ? 'Убрать из избранного' : 'Добавить в избранное';
    button.textContent = favorite ? (showingSaved ? 'Убрать' : 'Сохранено') : 'Сохранить';
    button.title = label;
    button.setAttribute('aria-pressed', String(favorite));
    button.setAttribute('aria-label', label);
}

function activeView() {
    return showingSaved ? views.saved : views.feed;
}

function showFilters() {
    const view = activeView();
    for (const button of sources) {
        button.setAttribute('aria-pressed', String(button.dataset.source === view.source));
    }
    sort.value = view.sort;
    priced.checked = view.priced;
    clear.hidden = !(view.q || view.source || query.value || view.priced || view.sort !== 'recent');
}

function applyFilters() {
    showFilters();
    if (records === null) return;
    const view = activeView();
    const rows = records.map(order => ({ order, time: orderTime(order), price: pricePerOrder(order.budget) }));
    const filtered = view.priced ? rows.filter(row => row.price !== null) : rows;
    filtered.sort((a, b) => {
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
    } else if (showingSaved && !view.q && !view.source && !view.priced) {
        notice.textContent = 'В избранном пока пусто.';
    } else if (!showingSaved && !view.q && !view.source && !view.priced) {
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
    const params = new URLSearchParams({ q: view.q, source: view.source, saved: showingSaved });
    refresh.disabled = true;
    retry.hidden = true;
    pagination.hidden = true;
    actionError.hidden = true;
    showFilters();
    list.replaceChildren();
    notice.textContent = 'Загружаю заказы...';
    try {
        const data = await api(`api/orders?${params}`, { signal: request.signal });
        if (request !== currentRequest) return;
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

function switchList(value) {
    if (showingSaved === value) return;
    showingSaved = value;
    feed.setAttribute('aria-pressed', String(!value));
    saved.setAttribute('aria-pressed', String(value));
    query.value = activeView().q;
    window.scrollTo(0, 0);
    loadOrders();
}

if (initData) {
    telegram.ready();
    telegram.expand();
    tabs.hidden = false;
    controls.hidden = false;
    search.addEventListener('submit', event => {
        event.preventDefault();
        const view = activeView();
        view.q = query.value.trim();
        query.value = view.q;
        view.page = 1;
        loadOrders();
    });
    query.addEventListener('input', showFilters);
    sort.addEventListener('change', () => {
        const view = activeView();
        view.sort = sort.value;
        view.page = 1;
        applyFilters();
    });
    priced.addEventListener('change', () => {
        const view = activeView();
        view.priced = priced.checked;
        view.page = 1;
        applyFilters();
    });
    for (const button of sources) {
        button.addEventListener('click', () => {
            const view = activeView();
            if (view.source === button.dataset.source) return;
            view.source = button.dataset.source;
            view.page = 1;
            loadOrders();
        });
    }
    clear.addEventListener('click', () => {
        const view = activeView();
        query.value = '';
        view.q = '';
        view.source = '';
        view.sort = 'recent';
        view.priced = false;
        view.page = 1;
        loadOrders();
    });
    feed.addEventListener('click', () => switchList(false));
    saved.addEventListener('click', () => switchList(true));
    refresh.addEventListener('click', () => loadOrders());
    retry.addEventListener('click', () => loadOrders());
    loadOrders();
}