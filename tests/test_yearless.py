"""Occasions with no year ("Open"): one occasion, not one per year. Made-up gifts."""

from datetime import date
from html import unescape

import pytest
from alembic import command
from sqlalchemy import func, select, text

from app.db import alembic_config, make_engine
from app.gifts import ensure_occasions, occasion_choices
from app.models import Occasion, OccasionType
from tests.test_gallery import USERS, add, clients, gift, ids  # noqa: F401  (fixtures)
from tests.test_settings import db, post, type_id


def add_open(client):
    resp = post(client, "/settings/occasions", name="Open", date_rule="ongoing")
    assert resp.status_code == 303, resp.text
    with db(client) as s:
        return s.scalar(select(Occasion.id).join(OccasionType).where(OccasionType.name == "Open"))


def test_ongoing_occasion_is_one_occasion_with_no_year(clients):
    abel, _ = clients
    add_open(abel)
    with db(abel) as s:
        t = s.scalar(select(OccasionType).where(OccasionType.name == "Open"))
        assert (t.date_rule, t.yearly) == ("none", False)
        [occasion] = s.scalars(select(Occasion).where(Occasion.type_id == t.id))
        assert (occasion.year, occasion.name) == (None, "Open")
        ensure_occasions(s, date(2027, 6, 1))  # a new year: still just the one
        assert s.scalar(select(func.count()).where(Occasion.type_id == t.id)) == 1


def test_open_is_offered_last_in_the_gift_form(clients):
    abel, _ = clients
    add_open(abel)
    with db(abel) as s:
        names = [o.name for o in occasion_choices(s, date.today())]
    assert names[-1] == "Open"
    form = abel.get("/gifts/new").text
    assert ">Open</option>" in form


def test_spending_on_open_shows_on_the_budget_page(clients, ids):
    abel, _ = clients
    open_id = add_open(abel)
    add(abel, recipients=f"person:{ids['Emma']}", title="Board game", price="10",
        occasion_id=str(open_id))
    page = abel.get(f"/budget?occasion={open_id}").text
    assert "Emma" in page and "$10" in page
    assert f'value="{open_id}"' in page  # in the occasion picker
    gallery = abel.get(f"/?occasion={open_id}").text
    assert "Board game" in gallery


@pytest.mark.parametrize("name, before, after", [
    ("Just Because", "none", "ongoing"),  # yearly to yearless
])
def test_whether_it_has_a_year_cannot_change(clients, name, before, after):
    abel, _ = clients
    resp = post(abel, f"/settings/occasions/{type_id(abel, name)}", name=name, date_rule=after)
    assert resp.status_code == 422 and "set when it's added" in unescape(resp.text)


def test_open_cannot_become_yearly(clients):
    abel, _ = clients
    add_open(abel)
    resp = post(abel, f"/settings/occasions/{type_id(abel, 'Open')}", name="Open",
                date_rule="none")
    assert resp.status_code == 422
    # Renaming it is fine.
    assert post(abel, f"/settings/occasions/{type_id(abel, 'Open')}", name="Stash",
                date_rule="ongoing").status_code == 303


def test_settings_offer_ongoing_only_when_adding_or_for_ongoing_ones(clients):
    abel, _ = clients
    add_open(abel)
    page = abel.get("/settings/occasions").text
    just_because = page[page.index('value="Just Because"'):].split("</form>")[0]
    assert 'value="ongoing"' not in just_because
    open_row = page[page.index('value="Open"'):].split("</form>")[0]
    assert 'value="ongoing" selected' in open_row and 'value="none"' not in open_row
    add_row = page[page.index("add-row"):].split("</form>")[0]
    assert 'value="ongoing"' in add_row


def test_upgrade_keeps_occasions_their_gifts_and_allows_no_year(tmp_path):
    """0009 rebuilds occasions, which gifts point at."""
    engine = make_engine(str(tmp_path))
    cfg = alembic_config(engine)
    command.upgrade(cfg, "0008")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO people (id, name, active) VALUES (1, 'Pat', 1)"))
        conn.execute(text("INSERT INTO occasion_types (id, name, date_rule) "
                          "VALUES (1, 'Just Because', 'none')"))
        conn.execute(text("INSERT INTO occasions (id, type_id, year) VALUES (7, 1, 2026)"))
        conn.execute(text("INSERT INTO gifts (title, recipient_person_id, occasion_id, status, "
                          "created_by_id, created_at, updated_at) VALUES ('Mug', 1, 7, 'bought', "
                          "1, '2026-10-01', '2026-10-01')"))
        conn.execute(text("INSERT INTO photos (id, uploaded_by_id, created_at) "
                          "VALUES ('p1', 1, '2026-10-01')"))
        conn.execute(text("INSERT INTO gift_photos VALUES (1, 'p1', 0)"))
    command.upgrade(cfg, "head")
    with engine.begin() as conn:
        assert conn.execute(text("SELECT id, type_id, year FROM occasions")).all() == [(7, 1, 2026)]
        assert conn.execute(text("SELECT title, occasion_id FROM gifts")).one() == ("Mug", 7)
        assert conn.execute(text("SELECT * FROM gift_photos")).all() == [(1, "p1", 0)]
        assert conn.execute(text("SELECT yearly FROM occasion_types")).scalar() == 1
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
        conn.execute(text("INSERT INTO occasions (type_id, year) VALUES (1, NULL)"))
        with pytest.raises(Exception, match="UNIQUE"):  # still one per type and year
            conn.execute(text("INSERT INTO occasions (type_id, year) VALUES (1, 2026)"))

    # Going back gives a yearless occasion a year its type doesn't use.
    command.downgrade(cfg, "0008")
    with engine.begin() as conn:
        years = conn.execute(text("SELECT year FROM occasions ORDER BY id")).scalars().all()
        assert years == [2026, 2027]
        assert conn.execute(text("SELECT occasion_id FROM gifts")).scalar() == 7
        with pytest.raises(Exception, match="CHECK constraint"):  # its checks survive
            conn.execute(text("UPDATE occasion_types SET date_rule = 'fixed'"))
