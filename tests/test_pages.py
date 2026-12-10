def test_home_page_redirects_to_sign_in_when_signed_out(client):
    response = client.get("/")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/sign-in")


def test_home_page_uses_the_ons_layout_when_signed_in(client):
    with client.session_transaction() as session:
        session["participant_id"] = "AAAA-BBBB-CCCC"

    response = client.get("/")

    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "<h1>Example page</h1>" in page
    assert 'class="ons-header' in page
    assert 'class="ons-footer' in page
