"""Several of the same gift: "One each" when picking several people, and Duplicate.

Copies get their own photo files (PhotoStore.copy says why). Made-up gifts.
"""

import re
from html import unescape

from sqlalchemy import select

from app.models import Gift
from tests.test_gallery import USERS, add, clients, gift, ids, upload  # noqa: F401  (fixtures)


def all_gifts(client):
    with client.app.state.sessionmaker() as session:
        return [gift(client, g) for g in session.scalars(select(Gift.id).order_by(Gift.id))]


def photo_file(client, photo_id):
    return client.app.state.photo_store.path(photo_id, "full")


# --- One each -------------------------------------------------------------------------

def test_one_each_saves_a_gift_per_person_at_full_price(clients, ids):
    abel, _ = clients
    photo = upload(abel)
    resp = abel.post("/gifts", follow_redirects=False, data={
        "recipients": [f"person:{ids[n]}" for n in ("Emma", "Elsa", "Shay")],
        "split": "each", "title": "Fidget", "price": "15", "source": "Craft fair",
        "photo_id": photo})
    assert resp.headers["location"] == "/?saved_many=3"
    gifts = all_gifts(abel)
    assert sorted(g.recipient_person_id for g in gifts) == sorted(
        ids[n] for n in ("Emma", "Elsa", "Shay"))
    assert {(g.title, g.cost_cents, g.source, g.recipient_group_id) for g in gifts} == {
        ("Fidget", 1500, "Craft fair", None)}
    photos = [p.id for g in gifts for p in g.photos]
    assert len(photos) == 3 and len(set(photos)) == 3 and photos[0] == photo
    assert all(photo_file(abel, p).exists() for p in photos)
    assert "Saved 3 gifts" in abel.get("/?saved_many=3").text


def test_one_gift_for_all_of_them_is_still_the_default(clients, ids):
    abel, _ = clients
    add(abel, recipients=[f"person:{ids['Emma']}", f"person:{ids['Elsa']}"], title="Swing")
    [shared] = all_gifts(abel)
    assert shared.recipient_group_id is not None


def test_one_each_counts_a_picked_group_as_one(clients, ids):
    abel, _ = clients
    abel.post("/gifts", data={"recipients": [f"person:{ids['Emma']}",
                                             f"group:{ids['group:Grandkids']}"],
                              "split": "each", "title": "Puzzle"})
    gifts = all_gifts(abel)
    assert len(gifts) == 2
    assert {g.recipient_group_id for g in gifts} == {None, ids["group:Grandkids"]}


def test_one_each_with_a_bad_recipient_saves_nothing(clients, ids):
    abel, _ = clients
    resp = abel.post("/gifts", data={"recipients": [f"person:{ids['Emma']}", "person:9999"],
                                     "split": "each", "title": "Kite"})
    assert resp.status_code == 422 and all_gifts(abel) == []


def test_one_each_including_me_keeps_my_view_of_the_others_photo(clients, ids):
    abel, jules = clients
    photo = upload(abel)
    abel.post("/gifts", data={"recipients": [f"person:{ids['Emma']}", f"person:{ids['Abel']}"],
                              "split": "each", "title": "Bricks", "photo_id": photo})
    emmas, mine = sorted(all_gifts(jules), key=lambda g: g.recipient_person_id != ids["Emma"])
    assert mine.recipient_person_id == ids["Abel"] and len(mine.photos) == 1
    # Abel still sees the photo on Emma's copy: the hidden copy has its own file.
    assert abel.get(f"/photos/{emmas.photos[0].id}/thumb").status_code == 200
    assert abel.get(f"/photos/{mine.photos[0].id}/thumb").status_code == 404


def test_a_gift_for_me_keeps_its_photo(clients, ids):
    # Photos used to be attached after saving, which needs a gift you can see.
    abel, jules = clients
    photo = upload(abel)
    abel.post("/gifts", data={"recipients": f"person:{ids['Abel']}", "photo_id": photo})
    [mine] = all_gifts(jules)
    assert [p.id for p in mine.photos] == [photo]


# --- Duplicate ------------------------------------------------------------------------

def test_duplicate_fills_in_everything_but_who_its_for(clients, ids):
    abel, _ = clients
    photo = upload(abel)
    original = add(abel, recipients=f"person:{ids['Emma']}", title="Toothcare", price="9",
                   source="Pharmacy", status="wrapped", notes="Blue one", photo_id=photo)
    assert f'href="/gifts/new?copy={original}"' in abel.get(f"/gifts/{original}").text
    html = abel.get(f"/gifts/new?copy={original}").text
    form = html[html.index('id="add-form"'):]
    assert 'value="Toothcare"' in form and 'value="9"' in form and 'value="Pharmacy"' in form
    assert re.search(r'value="wrapped"\s+selected', form) and "Blue one" in form
    assert f'name="copy_photo" value="{photo}" checked' in form
    assert not re.search(r'name="recipients"[^>]*checked', form)


def test_saving_a_duplicate_copies_the_photo(clients, ids):
    abel, _ = clients
    photo = upload(abel)
    original = add(abel, recipients=f"person:{ids['Emma']}", title="Kite", photo_id=photo)
    copy = add(abel, recipients=f"person:{ids['Elsa']}", title="Kite", copy_photo=photo)
    assert [p.id for p in gift(abel, original).photos] == [photo]
    [copied] = gift(abel, copy).photos
    assert copied.id != photo and photo_file(abel, copied.id).exists()


def test_duplicate_without_a_photo_you_unticked(clients, ids):
    abel, _ = clients
    original = add(abel, recipients=f"person:{ids['Emma']}", photo_id=upload(abel))
    copy = add(abel, recipients=f"person:{ids['Elsa']}")  # "Keep" unticked: nothing sent
    assert gift(abel, copy).photos == [] and len(gift(abel, original).photos) == 1


def test_cannot_duplicate_or_copy_photos_from_a_hidden_gift(clients, ids):
    abel, jules = clients
    photo = upload(jules)
    hidden = add(jules, recipients=f"person:{ids['Abel']}", title="Telescope", photo_id=photo)
    assert abel.get(f"/gifts/new?copy={hidden}").status_code == 404
    resp = abel.post("/gifts", data={"recipients": f"person:{ids['Emma']}", "copy_photo": photo})
    assert resp.status_code == 422 and "no longer available" in unescape(resp.text)
