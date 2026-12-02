const telegram = window.Telegram?.WebApp;
const initData = telegram?.initData;
const controls = document.querySelector('#controls');
const search = document.querySelector('#search');
const query = document.querySelector('#query');
const source = document.querySelector('#source');
const feed = document.querySelector('#feed');
const saved = document.querySelector('#saved');
const notice = document.querySelector('#notice');
const retry = document.querySelector('#retry');
const list = document.querySelector('#orders');
const more = document.querySelector('#more');
const pageSize = 10;
let showingSaved = false;
let orders = [];
let shown = 0;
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
    addText(article, 'p', order.source, 'meta');
    addText(article, 'h2', order.title);
    addText(article, 'p', order.budget || 'Бюджет не указан');
    const published = dateLabel(order.published_at);
    if (published) addText(article, 'p', `Опубликовано ${published}`, 'meta');
    if (order.status === 'open' && order.is_current) addText(article, 'p', 'Открыт при последнем сборе', 'meta');
    if (order.status === 'inactive') addText(article, 'p', 'Неактивен при последнем сборе', 'meta');
    if (order.status !== 'inactive' && !order.is_current) addText(article, 'p', 'Заказ пропал из списка биржи. Неизвестно, закрылся ли он.', 'meta');
    const lastSeen = dateLabel(order.last_seen);
    if (lastSeen) addText(article, 'p', `Последний сбор ${lastSeen}`, 'meta');
    if (order.description) {
        const text = order.description.length > 700 ? order.description.slice(0, 700) + '...' : order.description;
        addText(article, 'p', text, 'description');
    }
    const actions = addText(article, 'div', '', 'actions');
    const link = orderLink(order.url);
    if (link) {
        const open = addText(actions, 'a', 'Открыть заказ', 'open');
        open.href = link;
        open.target = '_blank';
        open.rel = 'noopener noreferrer';
        if (telegram?.openLink) open.addEventListener('click', event => {
            event.preventDefault();
            telegram.openLink(link);
        });
    }
    const button = addText(actions, 'button', order.is_favorite ? 'Убрать из избранного' : 'В избранное');
    button.type = 'button';
    button.disabled = saving.has(order.id);
    button.addEventListener('click', () => toggleFavorite(order, button));
    return article;
}

function render() {
    list.replaceChildren(...orders.slice(0, shown).map(card));
    if (orders.length) {
        notice.textContent = `Показано ${Math.min(shown, orders.length)} из ${orders.length}`;
    } else {
        notice.textContent = showingSaved ? 'Подходящих заказов в избранном нет.' : 'Подходящих заказов нет.';
    }
    more.hidden = orders.length <= shown;
}

async function loadOrders(visible = pageSize) {
    currentRequest?.abort();
    const request = new AbortController();
    currentRequest = request;
    const params = new URLSearchParams({ q: query.value.trim(), source: source.value, saved: showingSaved });
    retry.hidden = true;
    more.hidden = true;
    list.replaceChildren();
    notice.textContent = 'Загружаю заказы...';
    try {
        const data = await api(`api/orders?${params}`, { signal: request.signal });
        if (request !== currentRequest) return;
        orders = data;
        shown = visible;
        render();
    } catch (error) {
        if (request !== currentRequest || error.name === 'AbortError') return;
        notice.textContent = error.message || 'Не удалось загрузить заказы.';
        retry.hidden = false;
    }
}

async function toggleFavorite(order, button) {
    if (saving.has(order.id)) return;
    saving.add(order.id);
    button.disabled = true;
    const favorite = !order.is_favorite;
    const view = currentRequest;
    try {
        await api(`api/favorites/${order.id}?favorite=${favorite}`, { method: 'POST' });
        saving.delete(order.id);
        if (view !== currentRequest || !button.isConnected) {
            await loadOrders(Math.max(shown, pageSize));
            return;
        }
        order.is_favorite = favorite;
        if (showingSaved && !favorite) {
            orders = orders.filter(item => item.id !== order.id);
            render();
        } else {
            button.textContent = favorite ? 'Убрать из избранного' : 'В избранное';
        }
    } catch (error) {
        saving.delete(order.id);
        if (!button.isConnected && list.childElementCount) render();
        notice.textContent = error.message || 'Не удалось изменить избранное.';
    }
    button.disabled = false;
}

function switchList(value) {
    if (showingSaved === value) return;
    showingSaved = value;
    feed.setAttribute('aria-pressed', String(!value));
    saved.setAttribute('aria-pressed', String(value));
    query.value = '';
    source.value = '';
    loadOrders();
}

if (initData) {
    telegram.ready();
    telegram.expand();
    controls.hidden = false;
    search.addEventListener('submit', event => {
        event.preventDefault();
        loadOrders();
    });
    source.addEventListener('change', () => loadOrders());
    feed.addEventListener('click', () => switchList(false));
    saved.addEventListener('click', () => switchList(true));
    retry.addEventListener('click', () => loadOrders());
    more.addEventListener('click', () => {
        shown += pageSize;
        render();
    });
    loadOrders();
}
