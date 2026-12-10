def test_example_page_uses_the_ons_layout(client):
    # Simulate an authenticated participant
    with client.session_transaction() as session:
        session["participant_id"] = "TEST-PARTICIPANT"

    response = client.get("/")

    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "<h1>Example page</h1>" in page
    assert 'class="ons-header' in page
    assert 'class="ons-footer' in page


def test_unauthenticated_participant_is_redirected(client):
    response = client.get("/")

    assert response.status_code == 302
    assert response.location.endswith("/sign-in")