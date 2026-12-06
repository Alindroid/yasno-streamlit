"""Ясно — пилот с QR-кодами на ценниках."""

from collections import Counter, defaultdict
from datetime import date, timedelta
from html import escape
import json
import os
from pathlib import Path
import sqlite3
from urllib.parse import urlencode, urlsplit, urlunsplit
from uuid import uuid4

import streamlit as st

import storage as db
from catalog_data import FARM, PHOTO_INDEX, SHOP, SPECS
from labels import data_uri, qr_archive, qr_png

ROOT = Path(__file__).resolve().parent
MONTHS = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)
NAVIGATION = {
    FARM: (
        ("overview", "Обзор"), ("products", "Мои продукты"), ("batches", "Партии и даты"),
        ("labels", "QR для ценников"), ("reviews", "Отзывы"), ("analytics", "Аналитика"),
        ("profile", "Страница фермы"),
    ),
    SHOP: (
        ("overview", "Обзор"), ("products", "Продукты"), ("labels", "QR для ценников"),
        ("reviews", "Отзывы"), ("analytics", "Аналитика"), ("profile", "Настройки"),
    ),
}
PARENT_PAGE = {"product": "products", "new-batch": "batches", "roll": "labels", "new-product": "products"}


def url(page, mode=None, **params):
    values = {"page": page, **params}
    if mode:
        values["mode"] = mode
    return "?" + urlencode(values)


def go(page, mode, **params):
    st.query_params.from_dict({"page": page, "mode": mode, **params})
    st.rerun()


def link(label, target, classes=""):
    css = f' class="{escape(classes)}"' if classes else ""
    return f'<a{css} href="{escape(target)}">{escape(label)}</a>'


def brand():
    return '<a class="wordmark" href="?page=home"><span class="logo"></span>Ясно</a>'


def pretty_date(value, include_year=False):
    parsed = date.fromisoformat(value[:10])
    year = f" {parsed.year}" if include_year else ""
    return f"{parsed.day} {MONTHS[parsed.month - 1]}{year}"


def integer(value):
    return f"{value:,}".replace(",", " ")


def decimal(value):
    return f"{value:.1f}".replace(".", ",")


def headline(title, subtitle="", actions=()):
    buttons = "".join(link(label, target, "action " + style) for label, target, style in actions)
    description = f'<p class="kicker">{escape(subtitle)}</p>' if subtitle else ""
    controls = f'<div class="actions">{buttons}</div>' if buttons else ""
    st.html(f'<div class="page-head"><div>{description}<h1>{escape(title)}</h1></div>{controls}</div>')


def back(label, page, mode):
    st.html(link("← " + label, url(page, mode), "back-link"))


def alert():
    if message := st.session_state.pop("notice", None):
        st.success(message)


def public_url(page, mode, **params):
    base = os.environ.get("YASNO_PUBLIC_URL") or getattr(st.context, "url", None) or "http://localhost:8501"
    parts = urlsplit(base)
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", url(page, mode, **params)[1:], ""))


@st.cache_data(show_spinner=False, max_entries=64)
def qr(target):
    return qr_png(target)


def landing():
    example = url("passport", FARM, item="tvorog-9")
    image = data_uri(qr(public_url("passport", FARM, item="tvorog-9")))
    markup = (ROOT / "landing.html").read_text(encoding="utf-8")
    st.html(markup.replace("{{passport}}", escape(example)).replace("{{hero_qr}}", image))
    with st.container(key="pilot_panel"):
        intro, fields = st.columns([1.08, 1], gap="medium", vertical_alignment="center")
        with intro:
            st.html(
                '<div class="pilot-intro" id="pilot"><span class="eyebrow">Пилот</span>'
                '<h2>Подключиться к пилоту</h2>'
                '<p>Оставьте контакт, если хотите попробовать QR-ценники в своей лавке или на ферме.</p></div>'
            )
        with fields:
            alert()
            if not st.session_state.get("pilot_sent"):
                with st.form("pilot_form", border=False):
                    mode = st.radio("Кто вы", ("Ферма", "Лавка"), horizontal=True)
                    team = st.text_input("Название фермы или лавки", max_chars=120)
                    contact = st.text_input("Почта или телефон", max_chars=120)
                    submitted = st.form_submit_button("Отправить заявку", type="primary", width="stretch")
                if submitted:
                    if not team.strip() or not contact.strip():
                        st.error("Укажите название и контакт.")
                    else:
                        number = db.write(
                            "INSERT INTO pilot_requests (team, contact, mode, volume, created_at) VALUES (?, ?, ?, ?, ?)",
                            (team.strip(), contact.strip(), FARM if mode == "Ферма" else SHOP, "", db.now()),
                        )
                        st.session_state["notice"] = f"Заявка №{number} сохранена."
                        st.session_state["pilot_sent"] = True
                        st.rerun()
            elif st.button("Заполнить ещё одну заявку"):
                st.session_state.pop("pilot_sent", None)
                st.rerun()
    st.html(
        '<footer class="landing-footer"><div class="wrap">' + brand() + '<nav aria-label="Кабинеты">'
        + link("Кабинет фермы", url("overview", FARM))
        + link("Кабинет лавки", url("overview", SHOP))
        + '</nav></div></footer>'
    )


def sidebar(mode, page, review_count):
    active = PARENT_PAGE.get(page, page)
    nav = []
    for destination, label in NAVIGATION[mode]:
        current = ' aria-current="page"' if destination == active else ""
        count = f'<span class="nav-count">{review_count}</span>' if destination == "reviews" and review_count else ""
        nav.append(
            f'<a href="{escape(url(destination, mode))}"{current}><i></i>'
            f'<span>{label}</span>{count}</a>'
        )
    switch = link("Кабинет лавки", url("overview", SHOP)) if mode == FARM else link("Кабинет фермы", url("overview", FARM))
    with st.sidebar:
        st.html(
            '<div class="side-content">' + brand()
            + '<nav class="side-nav" aria-label="Кабинет">' + "".join(nav) + '</nav>'
            + '<div class="side-bottom"><div class="side-switch">' + switch
            + link("На сайт", url("home")) + '</div></div></div>'
        )


def display_metrics(cards):
    content = "".join(
        f'<article class="card metric"><span>{name}</span><div><strong>{value}</strong>'
        f'<small>{hint}</small></div></article>' for name, value, hint in cards
    )
    st.html(f'<div class="metrics">{content}</div>')


def period_window(mode, days):
    today = date.today()
    dates = [today - timedelta(days=offset) for offset in range(days - 1, -1, -1)]
    return dates, db.qr_activity(mode, dates[0], dates[-1])


def visit_totals(visits):
    totals = Counter()
    for visit in visits:
        totals[visit["product_id"]] += visit["visits"]
    return totals


def scan_chart(dates, visits):
    totals = Counter()
    for visit in visits:
        totals[visit["visit_day"]] += visit["visits"]
    series = [(day, totals[day.isoformat()]) for day in dates]
    with st.container(key="scan_card"):
        st.html('<h2 class="card-title">Переходы по QR по дням</h2>')
        maximum = max(totals.values(), default=0)
        if not maximum:
            st.html('<div class="chart-empty muted">За этот период переходов пока нет.</div>')
            return
        bars = []
        for day, value in series:
            label = f"{pretty_date(day.isoformat())} · {integer(value)} переходов"
            tone = " empty" if not value else " latest" if day == dates[-1] else ""
            height = max(2, round(value / maximum * 100, 2))
            bars.append(
                f'<details class="bar{tone}" name="visits" style="--level:{height}%">'
                f'<summary aria-label="{label}" title="{label}"></summary>'
                f'<span class="bar-value">{day:%d.%m} · {integer(value)}</span></details>'
            )
        indexes = (0, len(dates) // 3, 2 * len(dates) // 3, len(dates) - 1)
        marks = "".join(f'<span>{dates[index]:%d.%m}</span>' for index in indexes)
        st.html('<div class="chart"><div class="bars">' + "".join(bars)
                + f'</div><div class="chart-scale">{marks}</div></div>')


def display_table(headers, rows, caption="", classes=""):
    heading = f'<h2 class="card-title">{caption}</h2>' if caption else ""
    columns = "".join(f'<th scope="col">{label}</th>' for label in headers)
    st.html(
        f'<section class="card {classes}">{heading}<div class="table-scroll"><table>'
        f'<thead><tr>{columns}</tr></thead><tbody>{"".join(rows)}</tbody></table></div></section>'
    )


def products_table(mode, items, reviews, totals, days, overview=False):
    ratings = defaultdict(list)
    for review in reviews:
        ratings[review["product_id"]].append(review["rating"])
    cells = []
    for item in items:
        product_id = item["id"]
        scores = ratings[product_id]
        rating = decimal(sum(scores) / len(scores)) if scores else "—"
        name = link(item["name"], url("product", mode, item=product_id))
        feedback = link(str(len(scores)), url("reviews", mode, item=product_id), "pill green")
        cells.append(
            f'<tr><th scope="row">{name}</th><td>{integer(totals[product_id])}</td>'
            f'<td>{feedback}</td><td>{rating}</td></tr>'
        )
    display_table(
        ("Продукт", f"QR · {days} дней", "Отзывы", "Оценка"),
        cells, "Продукты пилота" if overview else "", "products-card",
    )


def stars(rating):
    return f'<span class="stars" aria-label="{rating} из 5">' + "★" * rating + "☆" * (5 - rating) + "</span>"


def review_cards(reviews, mode, overview=False):
    cards = []
    for review in (reviews[:3] if overview else reviews):
        title = link(
            review["name"], url("reviews", mode) + f'#review-{review["id"]}'
        ) if overview else escape(review["name"])
        meta = f'<small>{escape(review["author"])} · {pretty_date(review["created_at"], True)}</small>'
        cards.append(
            f'<article class="review" id="review-{review["id"]}">'
            f'<div class="review-title"><strong>{title}</strong>{stars(review["rating"])}</div>'
            f'<p>{escape(review["body"])}</p>{"" if overview else meta}</article>'
        )
    if not cards:
        cards.append('<p class="muted">Отзывов пока нет.</p>')
    title = (
        '<div class="card-heading"><h2 class="card-title">Новые отзывы</h2>'
        + link("Все отзывы", url("reviews", mode), "subtle-link") + '</div>'
    ) if overview else ""
    st.html(f'<section class="card reviews-card">{title}{"".join(cards)}</section>')


def popular_products(mode, items, totals):
    ranked = sorted(
        (item for item in items if totals[item["id"]]),
        key=lambda item: (-totals[item["id"]], item["name"].casefold()),
    )
    lines = []
    if ranked:
        largest = totals[ranked[0]["id"]]
        for item in ranked:
            count = totals[item["id"]]
            target = url("analytics", mode, item=item["id"])
            lines.append(
                f'<a class="area" href="{escape(target)}"><span>{escape(item["name"])}<b>{integer(count)}</b></span>'
                f'<span class="area-track"><i style="width:{count / largest * 100:.2f}%"></i></span></a>'
            )
    else:
        lines.append('<p class="muted">Первые переходы появятся после сканирования QR на ценнике.</p>')
        lines.append(link("Скачать QR", url("labels", mode), "text-link"))
    st.html('<section class="card area-card"><h2 class="card-title">Переходы по продуктам</h2>' + "".join(lines) + "</section>")


def overview(mode, profile, items, reviews):
    title = "Обзор фермы" if mode == FARM else "Обзор лавки"
    actions = (
        ("Скачать QR для ценника", url("labels", mode), "outline"),
        ("+ Новая партия", url("new-batch", mode), "solid") if mode == FARM
        else ("Смотреть аналитику", url("analytics", mode), "solid"),
    )
    headline(title, f'{profile["name"]} · {profile["location"]}', actions)
    dates, visits = period_window(mode, 7)
    totals = visit_totals(visits)
    average = decimal(sum(review["rating"] for review in reviews) / len(reviews)) if reviews else "—"
    display_metrics((
        ("Переходов по QR", integer(sum(totals.values())), "за 7 дней"),
        ("Товаров с переходами", integer(len(totals)), "за 7 дней"),
        ("Отзывов", integer(len(reviews)), "всего"),
        ("Средняя оценка", average, "из 5"),
    ))
    left, right = st.columns([1.62, 1], gap="small")
    with left:
        scan_chart(dates, visits)
    with right:
        popular_products(mode, items, totals)
    left, right = st.columns([1.62, 1], gap="small")
    with left:
        products_table(mode, items, reviews, totals, 7, overview=True)
    with right:
        review_cards(reviews, mode, overview=True)


def analytics(mode, profile, items, reviews, selected):
    headline("Аналитика фермы" if mode == FARM else "Аналитика лавки", profile["name"])
    left, right = st.columns(2)
    with left:
        period = st.segmented_control("Период", ("7 дней", "30 дней"), default="7 дней", key="analytics_period")
    with right:
        current = product_selector(items, selected, all_label="Все продукты")
    days = 30 if period == "30 дней" else 7
    dates, visits = period_window(mode, days)
    shown_visits = [visit for visit in visits if not current or visit["product_id"] == current]
    shown_items = [item for item in items if not current or item["id"] == current]
    scan_chart(dates, shown_visits)
    products_table(mode, shown_items, reviews, visit_totals(shown_visits), days)


def product_selector(items, selected=None, label="Продукт", all_label=None, key=None):
    named = {item["id"]: item["name"] for item in items}
    if all_label:
        named = {"": all_label, **named}
    options = list(named)
    index = options.index(selected) if selected in named else 0
    return st.selectbox(label, options, index=index, format_func=named.__getitem__, key=key)


def products_page(mode, items, reviews):
    headline("Мои продукты" if mode == FARM else "Продукты лавки")
    query = st.text_input("Поиск по названию", placeholder="Например, яблоки", max_chars=120)
    shown = [item for item in items if query.strip().casefold() in item["name"].casefold()]
    if shown:
        _, visits = period_window(mode, 7)
        products_table(mode, shown, reviews, visit_totals(visits), 7)
    else:
        st.info("Продукты не найдены.")


def edit_product(mode, item, ingredients):
    with st.container(key="product_editor"):
        with st.form(f'edit_{item["id"]}', border=False):
            updated = []
            for name, fraction, description in ingredients:
                value = st.text_area(name, value=description, max_chars=700)
                updated.append((name, fraction, value.strip()))
            allergens = st.text_input("Аллергены", value=item["allergens"], max_chars=300)
            nutrition = st.text_input("КБЖУ на 100 г", value=item["nutrition"], max_chars=300)
            submitted = st.form_submit_button("Сохранить карточку", type="primary")
        if submitted:
            db.write(
                "UPDATE products SET ingredients=?, allergens=?, nutrition=? WHERE id=?",
                (json.dumps(updated, ensure_ascii=False), allergens.strip(), nutrition.strip(), item["id"]),
            )
            st.session_state["notice"] = "Карточка сохранена."
            go("product", mode, item=item["id"])


def product_page(mode, item):
    back("Продукты", "products", mode)
    headline(
        item["name"], "",
        (
            ("Открыть паспорт", url("passport", mode, item=item["id"]), "outline"),
            ("QR для ценника", url("labels", mode, item=item["id"]), "solid"),
        ),
    )
    alert()
    ingredients = json.loads(item["ingredients"])
    st.html(ingredient_section(ingredients))
    with st.expander("Редактировать описание"):
        edit_product(mode, item, ingredients)
    st.html(link("Отзывы об этом продукте →", url("reviews", mode, item=item["id"]), "text-link"))


def batches_page(mode, items, selected):
    headline("Партии и даты", "", (("+ Новая партия", url("new-batch", mode, item=selected or ""), "solid"),))
    alert()
    current = product_selector(items, selected, all_label="Все продукты")
    cells = []
    for batch in db.batches_for(current):
        made = pretty_date(batch["made"], True)
        expires = pretty_date(batch["expires"], True) if batch["expires"] else SPECS[batch["product_id"]].storage
        target = url("passport", mode, item=batch["product_id"], batch=batch["id"])
        cells.append(
            f'<tr><th scope="row">{link(batch["name"], target)}</th><td>№ {escape(batch["id"])}</td>'
            f'<td>{made}</td><td>{escape(expires)}</td></tr>'
        )
    display_table(("Продукт", "Партия", "Собрано / сделано", "Годен до / хранение"), cells)


def new_batch(mode, items, selected):
    back("Партии и даты", "batches", mode)
    headline("Новая партия")
    with st.container(key="batch_editor"):
        product = product_selector(items, selected)
        spec = SPECS[product]
        with st.form("new_batch_form", border=False):
            left, right = st.columns(2)
            made = left.date_input("Дата сбора" if spec.storage else "Дата изготовления", value=date.today(), format="DD.MM.YYYY")
            expires = None if spec.storage else right.date_input("Годен до", value=date.today() + timedelta(days=5), format="DD.MM.YYYY")
            number = st.text_input("Номер партии", placeholder="Присвоится автоматически", max_chars=40)
            submitted = st.form_submit_button("Создать партию", type="primary")
        if submitted:
            if expires and expires < made:
                st.error("Срок годности должен быть не раньше даты производства.")
                return
            batch = number.strip() or f"{made:%y%m%d}-{uuid4().hex[:6].upper()}"
            try:
                db.write(
                    "INSERT INTO product_batches VALUES (?, ?, ?, ?)",
                    (batch, product, made.isoformat(), expires.isoformat() if expires else None),
                )
            except sqlite3.IntegrityError:
                st.error("Партия с таким номером уже существует.")
                return
            st.session_state["notice"] = f"Партия {batch} добавлена."
            go("batches", mode, item=product)


def label_page(mode, profile, items, selected):
    headline("QR для ценников")
    left, right = st.columns([1.2, 1], gap="medium")
    with left, st.container(key="qr_settings"):
        current = product_selector(items, selected, key=f"qr_product_{mode}")
        item = next(item for item in items if item["id"] == current)
        target = public_url("passport", mode, item=current, via="qr")
        image = qr(target)
        st.html('<p class="muted">Добавьте PNG на ценник выбранного продукта. QR открывает паспорт с текущей партией.</p>')
        st.download_button("Скачать QR для ценника (PNG)", image, f"yasno-{current}.png", "image/png", on_click="ignore", type="primary")
        archive = qr_archive(
            (product["id"], qr(public_url("passport", mode, item=product["id"], via="qr")))
            for product in items
        )
        st.download_button("Скачать QR всех семи продуктов (ZIP)", archive, "yasno-qr-pricetags.zip", "application/zip", on_click="ignore")
        st.html(link("Открыть паспорт ↗", url("passport", mode, item=current), "text-link"))
    with right:
        st.html(
            '<div class="card qr-preview"><span class="eyebrow">QR для ценника</span>'
            f'<img src="{data_uri(image)}" alt="QR-код паспорта: {escape(item["name"])}">'
            f'<strong>{escape(item["name"])}</strong><small>{escape(profile["name"])}</small></div>'
        )


def profile_page(mode, profile):
    caption = "Страница фермы" if mode == FARM else "Настройки"
    headline(caption, "", (("Открыть публичную страницу", url("catalog", mode), "outline"),))
    alert()
    with st.container(key="profile_editor"):
        with st.form(f"profile_{mode}", border=False):
            name = st.text_input("Название", value=profile["name"], max_chars=120)
            location = st.text_input("Город или регион", value=profile["location"], max_chars=120)
            about = st.text_area("Описание", value=profile["about"], max_chars=1500)
            submitted = st.form_submit_button("Сохранить", type="primary")
        if submitted:
            if not name.strip() or not location.strip():
                st.error("Укажите название и регион.")
                return
            db.write("UPDATE profiles SET name=?, location=?, about=? WHERE mode=?", (name.strip(), location.strip(), about.strip(), mode))
            st.session_state["notice"] = "Страница обновлена."
            st.rerun()


def review_form(mode, items, selected=None):
    alert()
    generation = st.session_state.get("review_form_generation", 0)
    with st.form(f"review_{mode}_{selected or 'all'}_{generation}", border=False):
        product_id = selected or product_selector(items)
        name = st.text_input("Ваше имя", placeholder="По желанию", max_chars=80)
        rating = st.segmented_control("Оценка", [1, 2, 3, 4, 5], format_func=lambda value: f"{value} ★")
        body = st.text_area("Отзыв", placeholder="Что понравилось?", max_chars=1500)
        submitted = st.form_submit_button("Отправить отзыв", type="primary", width="stretch")
    if submitted:
        if not rating or not body.strip():
            st.error("Выберите оценку и напишите отзыв.")
            return
        db.write(
            "INSERT INTO reviews (product_id, author, rating, body, created_at) VALUES (?, ?, ?, ?, ?)",
            (product_id, name.strip() or "Покупатель", rating, body.strip(), db.now()),
        )
        st.session_state["review_form_generation"] = generation + 1
        st.session_state["notice"] = "Спасибо! Ваш отзыв опубликован."
        st.rerun()


def reviews_page(mode, items, selected):
    headline("Отзывы о товарах лавки" if mode == SHOP else "Отзывы покупателей")
    left, right = st.columns([1.3, 1], gap="medium")
    with left:
        current = product_selector(items, selected, all_label="Все продукты", label="Отзывы о продукте")
        review_cards(db.reviews_for(current), mode)
    with right, st.container(key="review_editor"):
        st.html('<h2 class="card-title">Оставить отзыв</h2>')
        if current:
            st.html(f'<p class="muted">{escape(SPECS[current].name)}</p>')
        review_form(mode, items, current or None)


def public_header(profile, mode, farm_badge=False):
    initials = "".join(word[0].upper() for word in profile["name"].split()[:2])
    badge = '<span class="pill green">Ферма</span>' if farm_badge else ""
    st.html(
        '<div class="public-top"><div class="producer">'
        f'<span class="producer-mark">{escape(initials)}</span><div>'
        + link(profile["name"], url("catalog", mode), "producer-name")
        + f'<small>{escape(profile["location"])}</small></div></div>{badge}</div>'
    )


def photo(item):
    index = PHOTO_INDEX[item["id"]]
    return (
        f'<div class="food-photo photo-{index}" role="img" aria-label="{escape(item["name"])}"></div>'
    )


def catalog(mode, profile, items):
    public_header(profile, mode)
    headline(profile["name"])
    st.html(f'<p class="lead">{escape(profile["about"])}</p>')
    tiles = []
    for item in items:
        target = url("passport", mode, item=item["id"])
        tiles.append(
            f'<a class="card catalog-card" href="{escape(target)}">'
            + photo(item) + f'<span>{escape(item["name"])} →</span></a>'
        )
    st.html('<div class="catalog-grid">' + "".join(tiles) + '</div>')


def ingredient_section(ingredients):
    cards = []
    for name, fraction, description in ingredients:
        cards.append(
            '<div class="ingredient"><div>'
            f'<strong>{escape(name)}</strong><small>{escape(fraction)}</small></div>'
            f'<p>{escape(description)}</p></div>'
        )
    return '<section class="ingredients"><h2>Состав простыми словами</h2><div class="card">' + "".join(cards) + "</div></section>"


def register_scan(mode, item):
    if st.query_params.get("via") != "qr":
        return
    today = date.today()
    seen = st.session_state.setdefault("qr_seen", set())
    visit = (item["id"], mode, today)
    if visit not in seen:
        if "qr_session_id" not in st.session_state:
            st.session_state["qr_session_id"] = uuid4().hex
        db.record_qr_visit(st.session_state["qr_session_id"], item["id"], today, mode)
        seen.add(visit)


def passport(mode, farm, shop, item):
    register_scan(mode, item)
    spec = SPECS[item["id"]]
    public_header(farm, FARM, farm_badge=True)
    batches = db.batches_for(item["id"])
    requested = st.query_params.get("batch")
    batch = next((entry for entry in batches if entry["id"] == requested), None) if requested else batches[0]
    if batch is None:
        st.info("Эта партия отсутствует. Показана последняя партия продукта.")
        batch = batches[0]
    note = f'{spec.weight} · партия № {batch["id"]}'
    dates = (
        '<div class="passport-dates"><div><small>'
        + ("Собрано" if spec.storage else "Сделано") + f'</small><strong>{pretty_date(batch["made"])}</strong></div>'
    )
    if spec.storage:
        dates += f'<div><small>Хранение</small><strong>{escape(spec.storage)}</strong></div>'
    elif batch["expires"]:
        dates += f'<div><small>Годен до</small><strong>{pretty_date(batch["expires"])}</strong></div>'
    dates += "</div>"
    badges = "".join(f'<span class="badge">{escape(badge)}</span>' for badge in spec.badges)
    warning = ""
    if item["allergens"]:
        label = "Важно" if spec.id == "flower-honey" else "Аллергены"
        warning = f'<div class="passport-warning"><small>{label}</small><strong>{escape(item["allergens"])}</strong></div>'
    st.html(
        photo(item) + f'<h1 class="passport-title">{escape(item["name"])}</h1>'
        f'<p class="passport-note">{escape(note)}</p>{dates}<div class="badges">{badges}</div>{warning}'
    )
    st.html(ingredient_section(json.loads(item["ingredients"])))
    reviews = db.reviews_for(item["id"])
    rating = decimal(sum(review["rating"] for review in reviews) / len(reviews)) + " ★" if reviews else "—"
    st.html(
        f'<div class="card nutrition"><small>{escape(spec.nutrition_label)}</small><strong>{escape(item["nutrition"])}</strong></div>'
        f'<section class="passport-about"><span class="eyebrow">{escape(spec.about_label)}</span><p>{escape(spec.about)}</p>'
        f'<div class="passport-stats"><div><strong>{integer(len(reviews))}</strong><small>отзывов</small></div>'
        f'<div><strong>{rating}</strong><small>средняя оценка</small></div></div></section>'
        '<section class="card buy-card"><h2 class="card-title">Где купить ещё</h2>'
        + link(f'{shop["name"]} · {shop["location"]} →', url("catalog", SHOP), "text-link") + '</section>'
    )
    with st.container(key="passport_review"):
        st.html(
            f'<h2 class="card-title" id="leave-review">{escape(spec.prompt)}</h2>'
            '<p class="muted">Отзыв получит фермер.</p>'
        )
        review_form(mode, [item], item["id"])
    if reviews:
        st.html('<h2 class="section-title">Отзывы покупателей</h2>')
        review_cards(reviews, mode)
    st.html('<p class="passport-footer">' + link("Паспорт продукта работает на «Ясно»", url("home"), "subtle-link") + "</p>")


def main():
    st.set_page_config(page_title="Ясно", page_icon="🟨", layout="wide", initial_sidebar_state="auto")
    db.initialize()
    page = st.query_params.get("page", "home")
    mode = SHOP if st.query_params.get("mode") == SHOP else FARM
    theme = "shop" if mode == SHOP else "farm"
    st.html(f'<span class="theme-marker theme-{theme}"></span><style>{(ROOT / "styles.css").read_text(encoding="utf-8")}</style>')
    if page == "home":
        with st.container(key="landing"):
            landing()
        return

    profile = db.profile(mode)
    items = db.products()
    selected = st.query_params.get("item")
    item = next((product for product in items if product["id"] == selected), None)

    if page in {"passport", "catalog"}:
        with st.container(key="public_view"):
            if page == "catalog":
                catalog(mode, profile, items)
            elif item:
                with st.container(key="passport"):
                    passport(mode, db.profile(FARM), db.profile(SHOP), item)
            else:
                public_header(profile, mode)
                st.error("Этого продукта нет в каталоге пилота.")
                st.html(link("Все продукты", url("catalog", mode), "action outline"))
        return

    reviews = db.reviews_for()
    sidebar(mode, page, len(reviews))
    with st.container(key="dashboard"):
        if page == "overview":
            overview(mode, profile, items, reviews)
        elif page in {"products", "new-product"}:
            products_page(mode, items, reviews)
        elif page == "product":
            if item:
                product_page(mode, item)
            else:
                st.error("Этого продукта нет в каталоге пилота.")
                back("Продукты", "products", mode)
        elif page == "batches" and mode == FARM:
            batches_page(mode, items, selected)
        elif page == "new-batch" and mode == FARM:
            new_batch(mode, items, selected)
        elif page in {"labels", "roll"}:
            label_page(mode, profile, items, selected)
        elif page == "reviews":
            reviews_page(mode, items, selected)
        elif page == "profile":
            profile_page(mode, profile)
        elif page == "analytics":
            analytics(mode, profile, items, reviews, selected)
        else:
            st.warning("Страница не найдена.")
            back("Обзор", "overview", mode)


if __name__ == "__main__":
    main()
